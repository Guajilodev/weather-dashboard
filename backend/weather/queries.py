import math
import unicodedata
from collections.abc import Iterable
from datetime import datetime, timezone as dt_timezone
from typing import Any

from django.conf import settings
from django.db.models import Avg, BigIntegerField, Count, Max, Min, QuerySet
from django.db.models.functions import Cast, Extract, Floor, Upper

from weather.models import TrackedCity, WeatherData
from weather.validation import age_seconds, iso_z

TARGET_SERIES_POINTS = 180
MAX_EXPORT_ROWS = 50_000

_DEFAULT_CITY_COORDINATES: dict[str, tuple[float, float]] = {
    "buenos aires": (-34.6037, -58.3816),
    "madrid": (40.4168, -3.7038),
    "ciudad de mexico": (19.4326, -99.1332),
    "bogota": (4.711, -74.0721),
    "santiago": (-33.4489, -70.6693),
    "lima": (-12.0464, -77.0428),
}


def _fold_city_key(name: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_text.lower().split())


def bucket_seconds_for(window_hours: int) -> int:
    hours = window_hours if window_hours > 0 else 1
    raw = int(hours * 3600 / TARGET_SERIES_POINTS)
    return max(settings.WEATHER_FETCH_INTERVAL_SECONDS, raw, 1)


def _bucketed(queryset: QuerySet[WeatherData], bucket_seconds: int) -> QuerySet[WeatherData]:
    return queryset.annotate(
        bucket=Cast(
            Floor(Extract("timestamp", "epoch") / bucket_seconds),
            BigIntegerField(),
        )
    )


def _filter_by_cities(queryset: QuerySet[WeatherData], cities: list[str]) -> QuerySet[WeatherData]:
    upper_cities = [city.upper() for city in cities]
    return queryset.annotate(city_upper=Upper("city")).filter(city_upper__in=upper_cities)


def series(
    cities: Iterable[str],
    *,
    since: datetime,
    bucket_seconds: int,
) -> list[dict[str, Any]]:
    city_list = list(cities)
    if not city_list:
        return []

    queryset = _filter_by_cities(
        WeatherData.objects.filter(timestamp__gte=since), city_list
    )
    rows = (
        _bucketed(queryset, bucket_seconds)
        .values("city", "bucket")
        .annotate(
            temperature=Avg("temperature"),
            humidity=Avg("humidity"),
            wind_speed=Avg("wind_speed"),
        )
        .order_by("bucket", "city")
    )

    points: list[dict[str, Any]] = []
    for row in rows.iterator():
        moment = datetime.fromtimestamp(row["bucket"] * bucket_seconds, tz=dt_timezone.utc)
        points.append(
            {
                "timestamp": iso_z(moment),
                "city": row["city"],
                "temperature": round(float(row["temperature"]), 2),
                "humidity": round(float(row["humidity"]), 1),
                "wind_speed": round(float(row["wind_speed"]), 2),
            }
        )
    return points


def city_stats(cities: Iterable[str], *, since: datetime) -> dict[str, dict[str, Any]]:
    city_list = list(cities)
    if not city_list:
        return {}

    rows = (
        _filter_by_cities(WeatherData.objects.filter(timestamp__gte=since), city_list)
        .values("city")
        .annotate(
            samples=Count("id"),
            min_temperature=Min("temperature"),
            max_temperature=Max("temperature"),
            avg_temperature=Avg("temperature"),
            avg_humidity=Avg("humidity"),
            max_wind_speed=Max("wind_speed"),
            avg_wind_speed=Avg("wind_speed"),
        )
    )

    stats: dict[str, dict[str, Any]] = {}
    for row in rows:
        stats[row["city"]] = {
            "samples": int(row["samples"]),
            "min_temperature": _round(row["min_temperature"], 2),
            "max_temperature": _round(row["max_temperature"], 2),
            "avg_temperature": _round(row["avg_temperature"], 2),
            "avg_humidity": _round(row["avg_humidity"], 1),
            "max_wind_speed": _round(row["max_wind_speed"], 2),
            "avg_wind_speed": _round(row["avg_wind_speed"], 2),
        }
    return stats


def _round(value: Any, places: int) -> float | None:
    if value is None:
        return None
    return round(float(value), places)


def available_cities() -> list[str]:
    by_key: dict[str, str] = {}
    for city in WeatherData.objects.order_by().values_list("city", flat=True).distinct():
        by_key.setdefault(city.casefold(), city)
    for city in TrackedCity.objects.filter(
        latitude__isnull=False, longitude__isnull=False
    ).values_list("city", flat=True):
        by_key.setdefault(city.casefold(), city)
    return sorted(by_key.values(), key=str.casefold)


def city_coordinates(cities: Iterable[str]) -> dict[str, dict[str, float]]:
    city_list = list(cities)
    if not city_list:
        return {}

    stored = {
        _fold_city_key(row.city): {
            "lat": round(row.latitude, 4),
            "lon": round(row.longitude, 4),
        }
        for row in TrackedCity.objects.annotate(city_upper=Upper("city"))
        .filter(
            city_upper__in=[city.upper() for city in city_list],
            latitude__isnull=False,
            longitude__isnull=False,
        )
        .only("city", "latitude", "longitude")
        if math.isfinite(row.latitude) and math.isfinite(row.longitude)
    }

    resolved: dict[str, dict[str, float]] = {}
    for city in city_list:
        folded = _fold_city_key(city)
        coord = stored.get(folded)
        if coord is None:
            fallback = _DEFAULT_CITY_COORDINATES.get(folded)
            if fallback is not None:
                coord = {"lat": fallback[0], "lon": fallback[1]}
        if coord is not None:
            resolved[city] = coord
    return resolved


def latest_observation_per_city() -> list[dict[str, Any]]:
    rows = WeatherData.objects.order_by("city", "-timestamp").distinct("city")
    result = [
        {
            "city": row.city,
            "temperature": float(row.temperature),
            "timestamp": iso_z(row.timestamp),
            "age_seconds": age_seconds(row.timestamp),
        }
        for row in rows
    ]
    return sorted(result, key=lambda item: item["city"].casefold())


def weather_queryset(
    *,
    city: str | None,
    since: datetime | None,
    until: datetime | None,
) -> QuerySet[WeatherData]:
    queryset = WeatherData.objects.all()
    if city:
        queryset = queryset.filter(city__iexact=city)
    if since:
        queryset = queryset.filter(timestamp__gte=since)
    if until:
        queryset = queryset.filter(timestamp__lte=until)
    return queryset


def export_queryset(
    *,
    city: str | None,
    since: datetime | None,
    until: datetime | None,
) -> QuerySet[WeatherData]:
    return weather_queryset(city=city, since=since, until=until)[:MAX_EXPORT_ROWS]
