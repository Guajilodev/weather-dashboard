"""Read-side queries: aggregation and downsampling done in SQL.

Two rules kept this module honest:

1. No Python loop ever iterates a table to build a chart. Postgres aggregates and
   buckets; Python only maps rows to JSON.
2. The number of points returned is bounded by contract, not by luck. A 24h
   window at a 30s refresh interval is ~2880 rows per city; the dashboard asks
   for two cities, so an unbucketed series is 5760 points that no chart can
   render usefully.
"""

from __future__ import annotations

from datetime import datetime, timezone as dt_timezone
from typing import Any, Iterable

from django.db.models import Avg, Count, IntegerField, Max, Min, QuerySet
from django.db.models.functions import Cast, Extract

from weather.models import TrackedCity, WeatherData

# How many points one city contributes to a chart. Above this the client starts
# thinning the line anyway, so we save the bandwidth and the JSON parse.
TARGET_SERIES_POINTS = 180

# Hard ceiling for the CSV export. Anything larger is a data-extraction job, not
# a dashboard feature, and streaming 10M rows through a browser download is an
# outage waiting to happen.
MAX_EXPORT_ROWS = 50_000


def bucket_seconds_for(window_hours: int) -> int:
    """Pick a bucket size so the series stays close to TARGET_SERIES_POINTS.

    Never smaller than the refresh interval: averaging per-second buckets where
    the data arrives every 30s would just produce empty points.
    """
    from django.conf import settings

    if window_hours <= 0:
        window_hours = 1
    raw = int(window_hours * 3600 / TARGET_SERIES_POINTS)
    return max(settings.WEATHER_FETCH_INTERVAL_SECONDS, raw, 1)


def _bucketed(queryset: QuerySet[WeatherData], bucket_seconds: int) -> QuerySet:
    """Annotate each row with its bucket index (epoch // bucket_seconds)."""
    return queryset.annotate(
        bucket=Cast(Extract("timestamp", "epoch") / bucket_seconds, IntegerField())
    )


def series(
    cities: Iterable[str],
    *,
    since: datetime,
    bucket_seconds: int,
) -> list[dict[str, Any]]:
    """Downsampled time series for the given cities.

    One point per (city, bucket); each point is the mean of the observations that
    fall inside the bucket, which is why the chart stays smooth even when the
    refresh interval changes.
    """
    city_list = list(cities)
    if not city_list:
        return []

    queryset = WeatherData.objects.filter(city__in=city_list, timestamp__gte=since)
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
                "timestamp": moment.isoformat().replace("+00:00", "Z"),
                "city": row["city"],
                "temperature": round(float(row["temperature"]), 2),
                "humidity": round(float(row["humidity"]), 1),
                "wind_speed": round(float(row["wind_speed"]), 2),
            }
        )
    return points


def city_stats(cities: Iterable[str], *, since: datetime) -> dict[str, dict[str, Any]]:
    """Per-city aggregates for the window, keyed by city name."""
    city_list = list(cities)
    if not city_list:
        return {}

    rows = (
        WeatherData.objects.filter(city__in=city_list, timestamp__gte=since)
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
        count = int(row["samples"])
        stats[row["city"]] = {
            "samples": count,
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
    """Cities the UI can offer.

    Union of cities that have data and cities currently being tracked, so a city
    that was just selected appears in the picker even before its first row lands.
    """
    with_data = set(
        WeatherData.objects.order_by("city").values_list("city", flat=True).distinct()
    )
    tracked = set(TrackedCity.objects.order_by("city").values_list("city", flat=True))
    return sorted(with_data | tracked, key=str.casefold)


def latest_observation_per_city() -> list[dict[str, Any]]:
    """Diagnostics view: newest row for every city, with its age in seconds.

    DISTINCT ON is a Postgres feature that Django exposes through
    `.distinct("city")`. It turns "latest row per city" into one index scan of
    (city, timestamp DESC) instead of a full table read plus Python grouping.
    """
    from weather.validation import age_seconds, iso_z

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


def export_queryset(
    *,
    city: str | None,
    since: datetime | None,
    until: datetime | None,
) -> QuerySet[WeatherData]:
    """Rows for the CSV export, capped and ordered deterministically."""
    queryset = WeatherData.objects.all().order_by("-timestamp", "id")
    if city:
        queryset = queryset.filter(city__iexact=city)
    if since:
        queryset = queryset.filter(timestamp__gte=since)
    if until:
        queryset = queryset.filter(timestamp__lte=until)
    return queryset[:MAX_EXPORT_ROWS]
