"""HTTP API for the weather domain.

Every view here stays thin: validate input, delegate to weather/services or
weather/queries, serialise. The interesting logic lives outside so the Celery
task and the agent tools share it.
"""

from __future__ import annotations

import csv
import logging
import time
from datetime import timedelta
from typing import Any, Iterator

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import connection
from django.http import HttpRequest, JsonResponse, StreamingHttpResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET
from rest_framework.request import Request
from rest_framework.response import Response
from config.api import CsrfProtectedAPIView

from weather import queries
from weather.models import WeatherData
from weather.pagination import WeatherPagination
from weather.serializers import WeatherDataSerializer
from weather.services import openweather, snapshots
from weather.validation import (
    iso_z,
    normalize_city,
    normalize_city_list,
    parse_date_param,
    to_aware_end,
    to_aware_start,
)

logger = logging.getLogger("weather.api")


# ---------------------------------------------------------------------------
# GET /api/weather/
# ---------------------------------------------------------------------------
class WeatherListView(CsrfProtectedAPIView):
    """Paginated history.

    The paginator returns DRF's standard {count, next, previous, results}, and
    `count` is exactly the `total` AntD's Table needs, so the client never has to
    guess how many pages exist.
    """

    def get(self, request: Request) -> Response:
        city_raw = request.query_params.get("city")
        city = normalize_city(city_raw) if city_raw else None

        date_from = parse_date_param(request.query_params.get("from"), field="from")
        date_to = parse_date_param(request.query_params.get("to"), field="to")
        if date_from and date_to and date_from > date_to:
            raise ValidationError("El rango es inválido: 'from' es posterior a 'to'.")

        queryset = WeatherData.objects.all()
        if city:
            queryset = queryset.filter(city__iexact=city)
        if date_from:
            queryset = queryset.filter(timestamp__gte=to_aware_start(date_from))
        if date_to:
            queryset = queryset.filter(timestamp__lte=to_aware_end(date_to))

        paginator = WeatherPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = WeatherDataSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


# ---------------------------------------------------------------------------
# GET /api/weather/export/
# ---------------------------------------------------------------------------
# A spreadsheet treats a cell starting with any of these as a formula. Since city
# names are user-supplied, prefix them so a value like "=cmd|..." stays text.
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_cell(value: Any) -> Any:
    text = "" if value is None else str(value)
    if text and text[0] in _CSV_FORMULA_PREFIXES:
        return f"'{text}"
    return text


class _CsvEcho:
    """Minimal .write() sink that lets csv.writer drive a generator."""

    def write(self, value: str) -> str:
        return value


def _csv_rows(queryset: Any) -> Iterator[str]:
    writer = csv.writer(_CsvEcho())
    yield writer.writerow(["id", "city", "temperature", "humidity", "wind_speed", "timestamp"])
    for row in queryset.iterator(chunk_size=2000):
        yield writer.writerow(
            [
                row.id,
                _csv_cell(row.city),
                row.temperature,
                row.humidity,
                row.wind_speed,
                iso_z(row.timestamp),
            ]
        )


@require_GET
def weather_export_csv(request: HttpRequest) -> StreamingHttpResponse | JsonResponse:
    """Stream the filtered history as CSV.

    A plain Django view, not an APIView: DRF's finalize_response asserts on a
    DRF Response instance, and a streaming body cannot be one. Validation errors
    are therefore answered directly here.
    """
    try:
        city_raw = request.GET.get("city")
        city = normalize_city(city_raw) if city_raw else None
        date_from = parse_date_param(request.GET.get("from"), field="from")
        date_to = parse_date_param(request.GET.get("to"), field="to")
    except ValidationError as exc:
        return JsonResponse(
            {"error": {"status": 400, "detail": exc.messages}}, status=400
        )

    if date_from and date_to and date_from > date_to:
        return JsonResponse(
            {
                "error": {
                    "status": 400,
                    "detail": "El rango es inválido: 'from' es posterior a 'to'.",
                }
            },
            status=400,
        )

    queryset = queries.export_queryset(
        city=city,
        since=to_aware_start(date_from) if date_from else None,
        until=to_aware_end(date_to) if date_to else None,
    )

    stamp = timezone.now().strftime("%Y%m%d-%H%M%S")
    suffix = f"-{city.lower().replace(' ', '-')}" if city else ""
    filename = f"weather{suffix}-{stamp}.csv"

    response = StreamingHttpResponse(
        _csv_rows(queryset), content_type="text/csv; charset=utf-8"
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    # Never let a proxy cache a point-in-time export.
    response["Cache-Control"] = "no-store"
    logger.info("csv export city=%s from=%s to=%s", city, date_from, date_to)
    return response


# ---------------------------------------------------------------------------
# GET /api/dashboard-data/
# ---------------------------------------------------------------------------
class DashboardDataView(CsrfProtectedAPIView):
    """Everything the dashboard needs, in one round trip.

    Two cities means two snapshots, one downsampled series and one aggregate set.
    Four separate endpoints would mean four chances to show inconsistent numbers
    between panels while the beat scheduler writes new rows.
    """

    def get(self, request: Request) -> Response:
        raw_cities = request.query_params.get("cities")

        if raw_cities:
            cities = normalize_city_list(
                raw_cities, limit=settings.WEATHER_MAX_CITIES_PER_REQUEST
            )
        else:
            cities = queries.available_cities()[:2]

        window_hours = settings.WEATHER_SERIES_HOURS
        bucket_seconds = queries.bucket_seconds_for(window_hours)
        since = timezone.now() - timedelta(hours=window_hours)

        if not cities:
            return Response(
                {
                    "generated_at": iso_z(timezone.now()),
                    "window_hours": window_hours,
                    "bucket_seconds": bucket_seconds,
                    "refresh_interval_seconds": settings.WEATHER_FETCH_INTERVAL_SECONDS,
                    "provider_configured": openweather.is_configured(),
                    "cities": [],
                    "series": [],
                    "degraded": False,
                }
            )

        # This is the write that makes realtime honest: the cities someone is
        # actually looking at are the ones the beat scheduler keeps refreshing.
        snapshots.touch_tracked_cities(cities)

        current = snapshots.get_snapshots(cities)
        stats = queries.city_stats(cities, since=since)

        items = []
        for city, snap in zip(cities, current):
            items.append(
                {
                    "city": city,
                    "current": snap,
                    "stats": stats.get(city),
                    "status": "ok" if snap else "no_data",
                }
            )

        degraded = any(
            snap is not None and snap.get("source") == snapshots.SOURCE_DB_FALLBACK
            for snap in current
        )

        return Response(
            {
                "generated_at": iso_z(timezone.now()),
                "window_hours": window_hours,
                "bucket_seconds": bucket_seconds,
                "refresh_interval_seconds": settings.WEATHER_FETCH_INTERVAL_SECONDS,
                # Lets the UI distinguish "nobody configured a provider key" from
                # "the provider is down right now". They look identical in
                # `source` but mean very different things to the person watching.
                "provider_configured": openweather.is_configured(),
                "cities": items,
                "series": queries.series(cities, since=since, bucket_seconds=bucket_seconds),
                "degraded": degraded,
            }
        )


# ---------------------------------------------------------------------------
# GET /api/cities/
# ---------------------------------------------------------------------------
class CitiesView(CsrfProtectedAPIView):
    """City picker source.

    Free-text city entry would push a typo straight into an external API call and
    a database write. Offering the known set keeps input validation meaningful.
    """

    def get(self, request: Request) -> Response:
        return Response(
            {
                "cities": queries.available_cities(),
                "max_per_request": settings.WEATHER_MAX_CITIES_PER_REQUEST,
            }
        )


# ---------------------------------------------------------------------------
# GET /api/health/deps/
# ---------------------------------------------------------------------------
class HealthDepsView(CsrfProtectedAPIView):
    """Dependency report for humans and for the degraded-mode demo.

    The external provider is deliberately not called here: a health check that
    burns third-party quota is a health check that causes outages.
    """

    def get(self, request: Request) -> Response:
        return Response(
            {
                "postgres": self._postgres(),
                "redis": self._redis(),
                "openweather": {
                    "configured": openweather.is_configured(),
                    "detail": (
                        "OPENWEATHER_API_KEY presente"
                        if openweather.is_configured()
                        else "Sin API key: se sirve el histórico desde la base"
                    ),
                },
                "pipeline": {
                    "refresh_interval_seconds": settings.WEATHER_FETCH_INTERVAL_SECONDS,
                    "tracked_city_window_minutes": settings.WEATHER_TRACKED_CITY_WINDOW_MINUTES,
                    "error_cache_ttl_seconds": settings.WEATHER_ERROR_CACHE_TTL_SECONDS,
                    "tracked_cities": snapshots.tracked_cities(),
                },
                "latest_observations": queries.latest_observation_per_city(),
            }
        )

    @staticmethod
    def _postgres() -> dict[str, Any]:
        started = time.monotonic()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception as exc:
            logger.warning("postgres health check failed: %s", exc)
            return {"status": "down", "detail": type(exc).__name__}
        return {
            "status": "up",
            "latency_ms": round((time.monotonic() - started) * 1000, 2),
        }

    @staticmethod
    def _redis() -> dict[str, Any]:
        started = time.monotonic()
        try:
            cache.set("health:ping", "pong", 5)
            value = cache.get("health:ping")
        except Exception as exc:
            logger.warning("redis health check failed: %s", exc)
            return {"status": "down", "detail": type(exc).__name__}
        if value != "pong":
            return {"status": "down", "detail": "round-trip mismatch"}
        return {
            "status": "up",
            "latency_ms": round((time.monotonic() - started) * 1000, 2),
        }


# ---------------------------------------------------------------------------
# GET /api/csrf/
# ---------------------------------------------------------------------------
@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(CsrfProtectedAPIView):
    """Hands the browser the CSRF cookie before its first mutating request."""

    def get(self, request: Request) -> Response:
        return Response({"detail": "csrf cookie set"})
