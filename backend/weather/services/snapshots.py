"""Snapshot orchestration: cache -> external API -> database fallback.

This module is the only place that decides where a "current weather" answer comes
from. Endpoints and the Celery task both call into it, so the resilience rules
are enforced once instead of being re-implemented per caller.

Resolution order for one city (see README, decision D3/D6):

    Redis snapshot  ──hit──> source="cache"
        │ miss
        ▼
    negative cache  ──hit──> database            source="db_fallback"
        │ miss
        ▼
    database row younger than the window        source="cache"
        │ older or absent
        ▼
    external API ──ok──────> insert + broadcast source="live"
        └──failure──────────> negative cache + database  source="db_fallback"

`source` is part of the contract: the UI renders it, so "we are serving stale
data because the provider is down" is visible instead of silent.
"""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.db import connection, transaction
from django.utils import timezone

from weather.models import TrackedCity, WeatherData
from weather.services import openweather
from weather.services.openweather import OpenWeatherError
from weather.services.realtime import broadcast_observation
from weather.validation import age_seconds, iso_z, normalize_city

logger = logging.getLogger("weather.snapshots")

SOURCE_LIVE = "live"
SOURCE_CACHE = "cache"
SOURCE_DB_FALLBACK = "db_fallback"

_SNAPSHOT_PREFIX = "snapshot"
_ERROR_PREFIX = "error"


# ---------------------------------------------------------------------------
# Keys and payloads
# ---------------------------------------------------------------------------
def _snapshot_key(city: str) -> str:
    # casefold keeps "Buenos Aires" and "buenos aires" on the same key.
    return f"{_SNAPSHOT_PREFIX}:{city.casefold()}"


def _error_key(city: str) -> str:
    return f"{_ERROR_PREFIX}:{city.casefold()}"


def _row_to_payload(row: WeatherData) -> dict[str, Any]:
    """Cacheable form: everything except the derived `age_seconds`."""
    return {
        "city": row.city,
        "temperature": str(row.temperature),
        "humidity": row.humidity,
        "wind_speed": str(row.wind_speed),
        "timestamp": iso_z(row.timestamp),
    }


def _hydrate(payload: dict[str, Any], source: str) -> dict[str, Any]:
    """Turn a cached payload into the HTTP/WS shape, recomputing freshness."""
    moment = datetime.fromisoformat(payload["timestamp"].replace("Z", "+00:00"))
    return {
        "city": payload["city"],
        "temperature": float(payload["temperature"]),
        "humidity": int(payload["humidity"]),
        "wind_speed": float(payload["wind_speed"]),
        "timestamp": payload["timestamp"],
        "age_seconds": age_seconds(moment),
        "source": source,
    }


def _cache_ttl(payload: dict[str, Any]) -> int:
    """Remaining freshness of the payload, not a flat TTL.

    A row written by the beat scheduler 25s ago must only stay cached for the 5s
    it has left in the window; caching it for a full window would serve data that
    is already outside the refresh contract.
    """
    moment = datetime.fromisoformat(payload["timestamp"].replace("Z", "+00:00"))
    remaining = settings.WEATHER_FETCH_INTERVAL_SECONDS - age_seconds(moment)
    return max(1, remaining)


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------
def _acquire_city_lock(city: str) -> None:
    """Serialize writes for one city inside the current transaction.

    Without it, two concurrent requests both read "no recent row" and both
    insert. A transaction-scoped advisory lock keyed by the city name is the
    cheapest correct fix: it needs no extra table, it is released automatically
    on commit/rollback, and the statement is fixed with a bound parameter, so it
    adds no injection surface.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [city])


def persist_observation(
    city: str,
    *,
    temperature: Decimal | float,
    humidity: int,
    wind_speed: Decimal | float,
    observed_at: datetime | None = None,
    force: bool = False,
) -> tuple[WeatherData, bool]:
    """Store one observation, respecting the per-city dedupe window.

    Returns (row, created). When a row already exists inside the window the
    existing row is returned untouched -- history stays meaningful instead of
    filling with duplicates every time two browsers ask for the same city.
    """
    city = normalize_city(city)
    timestamp = observed_at or timezone.now()
    window = settings.WEATHER_FETCH_INTERVAL_SECONDS

    with transaction.atomic():
        _acquire_city_lock(city)

        if not force:
            # Identity first: one observation instant is one observation. The
            # window below measures the *age of the observation*, so a provider
            # timestamp older than the fetch interval could never be deduplicated
            # and was written again on every tick (measured live: 50 rows for 5
            # distinct timestamps).
            duplicate = WeatherData.objects.filter(
                city=city, timestamp=timestamp
            ).first()
            if duplicate is not None:
                logger.debug(
                    "duplicate observation city=%s timestamp=%s", city, timestamp
                )
                return duplicate, False

            latest = (
                WeatherData.objects.filter(city=city).order_by("-timestamp").first()
            )
            if latest is not None and age_seconds(latest.timestamp) < window:
                logger.debug(
                    "dedupe window hit city=%s age_seconds=%s",
                    city,
                    age_seconds(latest.timestamp),
                )
                return latest, False

        row = WeatherData.objects.create(
            city=city,
            temperature=temperature,
            humidity=humidity,
            wind_speed=wind_speed,
            timestamp=timestamp,
        )

    logger.info(
        "observation stored city=%s temperature=%s humidity=%s wind_speed=%s",
        row.city,
        row.temperature,
        row.humidity,
        row.wind_speed,
    )
    # Emitted after the transaction commits, so a rolled-back row is never
    # announced to clients.
    broadcast_observation(row)
    return row, True


def touch_tracked_city(city: str) -> None:
    """Mark a city as currently observed by someone's dashboard.

    Only the request path calls this. The beat scheduler must never refresh it,
    otherwise every tracked city would renew its own lease and be refreshed
    forever, even with nobody watching.
    """
    city = normalize_city(city)
    TrackedCity.objects.update_or_create(
        city=city, defaults={"last_requested_at": timezone.now()}
    )


def touch_tracked_cities(cities: list[str]) -> None:
    for city in cities:
        touch_tracked_city(city)


def tracked_cities(*, window_minutes: int | None = None) -> list[str]:
    """Cities requested inside the tracking window, most recently seen first."""
    window = window_minutes or settings.WEATHER_TRACKED_CITY_WINDOW_MINUTES
    cutoff = timezone.now() - timezone.timedelta(minutes=window)
    return list(
        TrackedCity.objects.filter(last_requested_at__gte=cutoff)
        .order_by("-last_requested_at")
        .values_list("city", flat=True)
    )


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------
def _latest_row(city: str) -> WeatherData | None:
    return WeatherData.objects.filter(city=city).order_by("-timestamp").first()


def _db_fallback(city: str, *, reason: str) -> dict[str, Any] | None:
    row = _latest_row(city)
    if row is None:
        logger.warning("no data available city=%s reason=%s", city, reason)
        return None

    age = age_seconds(row.timestamp)
    logger.warning(
        "serving database fallback city=%s reason=%s age_seconds=%s", city, reason, age
    )
    return _hydrate(_row_to_payload(row), SOURCE_DB_FALLBACK)


def _fetch_and_store(city: str) -> dict[str, Any] | None:
    try:
        observation = openweather.fetch_current(city)
    except openweather.CityNotFound as exc:
        # A city the provider does not know will not start existing in 15s, but a
        # short negative cache still prevents a retry storm from the UI.
        cache.set(
            _error_key(city), "CityNotFound", settings.WEATHER_ERROR_CACHE_TTL_SECONDS
        )
        logger.info("city not found at provider city=%s error=%s", city, exc)
        return _db_fallback(city, reason="city_not_found")
    except OpenWeatherError as exc:
        cache.set(
            _error_key(city), type(exc).__name__, settings.WEATHER_ERROR_CACHE_TTL_SECONDS
        )
        logger.warning("provider failure city=%s error=%s", city, exc)
        return _db_fallback(city, reason=type(exc).__name__)
    except Exception:
        logger.exception("unexpected provider failure city=%s", city)
        return _db_fallback(city, reason="unexpected_error")

    row, created = persist_observation(
        city,
        temperature=observation.temperature,
        humidity=observation.humidity,
        wind_speed=observation.wind_speed,
        observed_at=observation.observed_at,
    )

    payload = _row_to_payload(row)
    cache.set(_snapshot_key(city), payload, _cache_ttl(payload))
    cache.delete(_error_key(city))

    return _hydrate(payload, SOURCE_LIVE if created else SOURCE_CACHE)


def get_snapshot(city: str, *, allow_fetch: bool = True) -> dict[str, Any] | None:
    """Resolve the current weather for one city.

    Returns None only when there is nothing at all to show: no cache, no recent
    row, and no historical row to fall back to.
    """
    city = normalize_city(city)

    cached = cache.get(_snapshot_key(city))
    if cached:
        logger.debug("snapshot cache hit city=%s", city)
        return _hydrate(cached, SOURCE_CACHE)

    if not allow_fetch:
        row = _latest_row(city)
        if row is None:
            return None
        return _hydrate(_row_to_payload(row), SOURCE_DB_FALLBACK)

    error_marker = cache.get(_error_key(city))
    if error_marker:
        logger.info("negative cache hit city=%s marker=%s", city, error_marker)
        return _db_fallback(city, reason=f"cached_{error_marker}")

    latest = _latest_row(city)
    if latest is not None and age_seconds(latest.timestamp) < settings.WEATHER_FETCH_INTERVAL_SECONDS:
        payload = _row_to_payload(latest)
        cache.set(_snapshot_key(city), payload, _cache_ttl(payload))
        return _hydrate(payload, SOURCE_CACHE)

    return _fetch_and_store(city)


def get_snapshots(cities: list[str], *, allow_fetch: bool = True) -> list[dict[str, Any] | None]:
    """Resolve several cities, preserving the requested order.

    Sequential by design: the dedupe window and the advisory lock are per city,
    and the dashboard asks for at most three. A thread pool here would add
    concurrency risk to save milliseconds against a 30s refresh contract.
    """
    return [get_snapshot(city, allow_fetch=allow_fetch) for city in cities]


def refresh_city(city: str) -> tuple[WeatherData | None, bool]:
    """Refresh one tracked city regardless of the cache (used by Celery beat).

    Returns (row, created). A provider failure returns (None, False) -- the task
    must keep going for the remaining cities instead of aborting the whole tick.
    """
    city = normalize_city(city)

    if cache.get(_error_key(city)):
        logger.info("skipping refresh during negative cache city=%s", city)
        return None, False

    try:
        observation = openweather.fetch_current(city)
    except OpenWeatherError as exc:
        cache.set(
            _error_key(city), type(exc).__name__, settings.WEATHER_ERROR_CACHE_TTL_SECONDS
        )
        logger.warning("refresh failed city=%s error=%s", city, exc)
        return None, False
    except Exception:
        logger.exception("unexpected refresh failure city=%s", city)
        return None, False

    row, created = persist_observation(
        city,
        temperature=observation.temperature,
        humidity=observation.humidity,
        wind_speed=observation.wind_speed,
        observed_at=observation.observed_at,
    )

    payload = _row_to_payload(row)
    cache.set(_snapshot_key(city), payload, _cache_ttl(payload))
    cache.delete(_error_key(city))
    return row, created
