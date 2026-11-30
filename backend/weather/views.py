import csv
import logging
import time
import unicodedata
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import connection
from django.http import StreamingHttpResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from weather import queries
from weather.pagination import WeatherPagination
from weather.serializers import WeatherDataSerializer
from weather.services import open_meteo, snapshots
from weather.validation import (
    iso_z,
    normalize_city,
    normalize_city_list,
    parse_date_param,
    parse_timezone,
    to_aware_end,
    to_aware_start,
)

logger = logging.getLogger("weather.api")

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _parse_weather_filters(
    request: Request,
) -> tuple[str | None, date | None, date | None, ZoneInfo]:
    city_raw = request.query_params.get("city")
    city = normalize_city(city_raw) if city_raw else None
    date_from = parse_date_param(request.query_params.get("from"), field="from")
    date_to = parse_date_param(request.query_params.get("to"), field="to")
    tz = parse_timezone(request.query_params.get("tz"))
    if date_from and date_to and date_from > date_to:
        raise ValidationError("El rango de fechas no es válido: la fecha inicial es posterior a la final.")
    return city, date_from, date_to, tz


class WeatherListView(APIView):
    def get(self, request: Request) -> Response:
        city, date_from, date_to, tz = _parse_weather_filters(request)
        queryset = queries.weather_queryset(
            city=city,
            since=to_aware_start(date_from, tz) if date_from else None,
            until=to_aware_end(date_to, tz) if date_to else None,
        )

        paginator = WeatherPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = WeatherDataSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


def _csv_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    if text and text[0] in _CSV_FORMULA_PREFIXES:
        return f"'{text}"
    return text


class _CsvEcho:
    def write(self, value: str) -> str:
        return value


def _csv_rows(queryset: Any) -> Iterator[str]:
    writer = csv.writer(_CsvEcho())
    yield writer.writerow(
        [
            "id",
            "city",
            "condition",
            "temperature",
            "feels_like",
            "humidity",
            "wind_speed",
            "pressure",
            "timestamp",
        ]
    )
    for row in queryset.iterator(chunk_size=2000):
        yield writer.writerow(
            [
                row.id,
                _csv_cell(row.city),
                row.condition,
                row.temperature,
                row.feels_like,
                row.humidity,
                row.wind_speed,
                row.pressure,
                iso_z(row.timestamp),
            ]
        )


def _ascii_slug(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return normalized.lower().replace(" ", "-")


class WeatherExportView(APIView):
    def get(self, request: Request) -> StreamingHttpResponse:
        city, date_from, date_to, tz = _parse_weather_filters(request)
        queryset = queries.export_queryset(
            city=city,
            since=to_aware_start(date_from, tz) if date_from else None,
            until=to_aware_end(date_to, tz) if date_to else None,
        )

        stamp = timezone.now().strftime("%Y%m%d-%H%M%S")
        utf8_name = f"weather-{city.lower().replace(' ', '-')}-{stamp}.csv" if city else f"weather-{stamp}.csv"
        ascii_name = f"weather-{_ascii_slug(city)}-{stamp}.csv" if city else f"weather-{stamp}.csv"

        response = StreamingHttpResponse(
            _csv_rows(queryset), content_type="text/csv; charset=utf-8"
        )
        response["Content-Disposition"] = (
            f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(utf8_name)}"
        )
        response["Cache-Control"] = "no-store"
        logger.info("csv export city=%s from=%s to=%s", city, date_from, date_to)
        return response


def _forecast_payload(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "timestamp": row["timestamp"],
            "temperature": row["temperature"],
            "humidity": row["humidity"],
            "wind_speed": row["wind_speed"],
            "precipitation_probability": row["precipitation_probability"],
            "condition": row["condition"],
        }
        for row in rows
    ]


_SERIES_GAP_THRESHOLD = timedelta(minutes=90)
_GAP_EDGE_MARGIN = timedelta(minutes=15)


def _parse_iso_utc(raw: str) -> datetime:
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def _city_gaps(
    series_points: list[dict[str, Any]], city: str
) -> list[tuple[datetime, datetime]]:
    folded = city.casefold()
    stamps = sorted(
        _parse_iso_utc(point["timestamp"])
        for point in series_points
        if point["city"].casefold() == folded
    )
    return [
        (left, right)
        for left, right in zip(stamps, stamps[1:])
        if right - left > _SERIES_GAP_THRESHOLD
    ]


def _in_any_gap(moment: datetime, gaps: list[tuple[datetime, datetime]]) -> bool:
    return any(
        left + _GAP_EDGE_MARGIN <= moment <= right - _GAP_EDGE_MARGIN
        for left, right in gaps
    )


def _complete_sparse_series(
    items: list[dict[str, Any]],
    series_points: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Completa con horas del proveedor (Redis-only, `estimated: true`) tanto
    ciudades con < 2 observaciones como huecos internos > 90 min."""
    for point in series_points:
        point.setdefault("estimated", False)

    if settings.WEATHER_SERIES_HOURS < settings.WEATHER_RECENT_HOURS:
        return series_points

    for item in items:
        city = item["city"]
        samples = (item["stats"] or {}).get("samples", 0)
        if samples < snapshots.MIN_WINDOW_OBSERVATIONS:
            for row in snapshots.get_recent_points(city):
                series_points.append({**row, "city": city, "estimated": True})
            continue

        gaps = _city_gaps(series_points, city)
        if not gaps:
            continue

        for row in snapshots.get_recent_points(
            city, hours=settings.WEATHER_SERIES_HOURS
        ):
            if _in_any_gap(_parse_iso_utc(row["timestamp"]), gaps):
                series_points.append({**row, "city": city, "estimated": True})

    series_points.sort(key=lambda point: (point["timestamp"], point["city"]))
    return series_points


class DashboardDataView(APIView):
    def get(self, request: Request) -> Response:
        raw_cities = request.query_params.get("cities")
        cities = (
            normalize_city_list(raw_cities, limit=settings.WEATHER_MAX_CITIES_PER_REQUEST)
            if raw_cities
            else queries.available_cities()[:2]
        )

        window_hours = settings.WEATHER_SERIES_HOURS
        bucket_seconds = queries.bucket_seconds_for(window_hours)
        since = timezone.now() - timedelta(hours=window_hours)

        items: list[dict[str, Any]] = []
        series_points: list[dict[str, Any]] = []
        degraded = False

        if cities:
            current = snapshots.get_snapshots(cities)
            valid_cities = [snap["city"] for snap in current if snap is not None]
            if valid_cities:
                snapshots.touch_tracked_cities(valid_cities)
            stats_by_city = {
                name.casefold(): values
                for name, values in queries.city_stats(cities, since=since).items()
            }
            canonical_names = [
                snap["city"] if snap else city
                for city, snap in zip(cities, current)
            ]
            coords_by_city = {
                name.casefold(): coord
                for name, coord in queries.city_coordinates(canonical_names).items()
            }

            for city, snap, canonical_city in zip(cities, current, canonical_names):
                items.append(
                    {
                        "city": canonical_city,
                        "current": snap,
                        "stats": stats_by_city.get(city.casefold()),
                        "coordinates": coords_by_city.get(canonical_city.casefold()),
                        "forecast": _forecast_payload(snapshots.get_forecast(canonical_city)),
                        "status": "ok" if snap else "no_data",
                    }
                )

            degraded = any(
                snap is not None and snap.get("source") == snapshots.SOURCE_DB_FALLBACK
                for snap in current
            )
            series_points = queries.series(
                cities, since=since, bucket_seconds=bucket_seconds
            )
            series_points = _complete_sparse_series(items, series_points)

        return Response(
            {
                "generated_at": iso_z(timezone.now()),
                "window_hours": window_hours,
                "bucket_seconds": bucket_seconds,
                "refresh_interval_seconds": settings.WEATHER_FETCH_INTERVAL_SECONDS,
                "cities": items,
                "series": series_points,
                "degraded": degraded,
            }
        )


class CitiesView(APIView):
    def get(self, request: Request) -> Response:
        available = queries.available_cities()
        return Response(
            {
                "cities": available,
                "coordinates": queries.city_coordinates(available),
                "max_per_request": settings.WEATHER_MAX_CITIES_PER_REQUEST,
            }
        )


def _fold_text(value: str) -> str:
    return (
        unicodedata.normalize("NFKD", value)
        .encode("ascii", "ignore")
        .decode("ascii")
        .casefold()
    )


def _format_suggestion(name: str, state: str = "", country: str = "") -> dict[str, str]:
    parts = [part for part in (name, state, country) if part]
    return {
        "name": name,
        "state": state,
        "country": country,
        "label": ", ".join(parts),
    }


class CitySearchView(APIView):
    def get(self, request: Request) -> Response:
        raw_query = (request.query_params.get("q") or "").strip()
        if len(raw_query) < 2:
            return Response({"results": []})

        query = normalize_city(raw_query)
        cache_key = f"geo_search:{query.casefold()}"
        cached = cache.get(cache_key)
        if cached is not None:
            return Response({"results": cached})

        results: list[dict[str, str]] = []
        try:
            suggestions = open_meteo.search_cities(query, limit=6)
        except open_meteo.OpenMeteoError:
            suggestions = []
        else:
            for item in suggestions:
                try:
                    clean_name = normalize_city(item.name)
                except ValidationError:
                    continue
                results.append(_format_suggestion(clean_name, item.state, item.country))
            cache.set(cache_key, results, settings.WEATHER_GEOCODING_CACHE_TTL_SECONDS)
            return Response({"results": results})

        folded = _fold_text(query)
        local_matches = [
            _format_suggestion(city)
            for city in queries.available_cities()
            if folded in _fold_text(city)
        ][:6]
        return Response({"results": local_matches})


@method_decorator(never_cache, name="dispatch")
class HealthDepsView(APIView):
    def get(self, request: Request) -> Response:
        postgres = self._postgres()
        postgres_up = postgres["status"] == "up"
        return Response(
            {
                "postgres": postgres,
                "redis": self._redis(),
                "provider": {"name": "Open-Meteo"},
                "pipeline": {
                    "refresh_interval_seconds": settings.WEATHER_FETCH_INTERVAL_SECONDS,
                    "tracked_city_window_minutes": settings.WEATHER_TRACKED_CITY_WINDOW_MINUTES,
                    "error_cache_ttl_seconds": settings.WEATHER_ERROR_CACHE_TTL_SECONDS,
                    "tracked_cities": snapshots.tracked_cities() if postgres_up else [],
                },
                "latest_observations": (
                    queries.latest_observation_per_city() if postgres_up else []
                ),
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
            return {"status": "down", "detail": "Error de verificación de caché."}
        return {
            "status": "up",
            "latency_ms": round((time.monotonic() - started) * 1000, 2),
        }


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(APIView):
    def get(self, request: Request) -> Response:
        return Response({"detail": "csrf cookie set"})
