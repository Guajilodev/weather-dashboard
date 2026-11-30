import logging
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from weather.models import TrackedCity, WeatherData
from weather.services import openweather
from weather.services.openweather import OpenWeatherError
from weather.services.realtime import SOURCE_LIVE, broadcast_observation, snapshot_payload
from weather.validation import age_seconds, iso_z, normalize_city

logger = logging.getLogger("weather.snapshots")

SOURCE_CACHE = "cache"
SOURCE_DB_FALLBACK = "db_fallback"

_SNAPSHOT_PREFIX = "snapshot"
_ERROR_PREFIX = "error"


def _snapshot_key(city: str) -> str:
    return f"{_SNAPSHOT_PREFIX}:{city.casefold()}"


def _error_key(city: str) -> str:
    return f"{_ERROR_PREFIX}:{city.casefold()}"


def is_negatively_cached(city: str) -> bool:
    return bool(cache.get(_error_key(city)))


def _row_to_cache(row: WeatherData) -> dict[str, Any]:
    return {
        "city": row.city,
        "temperature": str(row.temperature),
        "humidity": row.humidity,
        "wind_speed": str(row.wind_speed),
        "timestamp": iso_z(row.timestamp),
    }


def _hydrate(payload: dict[str, Any], source: str) -> dict[str, Any]:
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


def _acquire_city_lock(city: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [city.casefold()])


def persist_observation(
    city: str,
    *,
    temperature: Decimal | float,
    humidity: int,
    wind_speed: Decimal | float,
    observed_at: datetime | None = None,
) -> tuple[WeatherData, bool]:
    city = normalize_city(city)
    timestamp = observed_at or timezone.now()
    window = settings.WEATHER_FETCH_INTERVAL_SECONDS

    with transaction.atomic():
        _acquire_city_lock(city)

        duplicate = WeatherData.objects.filter(
            city__iexact=city, timestamp=timestamp
        ).first()
        if duplicate is not None:
            return duplicate, False

        latest = (
            WeatherData.objects.filter(city__iexact=city)
            .order_by("-timestamp", "-id")
            .first()
        )
        if latest is not None and age_seconds(latest.timestamp) < window:
            return latest, False

        canonical_city = latest.city if latest is not None else city
        row = WeatherData.objects.create(
            city=canonical_city,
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
    broadcast_observation(row)
    return row, True


def touch_tracked_city(city: str) -> None:
    city = normalize_city(city)
    now = timezone.now()
    existing = TrackedCity.objects.filter(city__iexact=city).first()
    if existing is not None:
        existing.last_requested_at = now
        existing.save(update_fields=["last_requested_at"])
        return
    TrackedCity.objects.update_or_create(
        city=city, defaults={"last_requested_at": now}
    )


def touch_tracked_cities(cities: list[str]) -> None:
    for city in cities:
        touch_tracked_city(city)


def tracked_cities() -> list[str]:
    cutoff = timezone.now() - timedelta(minutes=settings.WEATHER_TRACKED_CITY_WINDOW_MINUTES)
    return list(
        TrackedCity.objects.filter(last_requested_at__gte=cutoff)
        .order_by("-last_requested_at")
        .values_list("city", flat=True)
    )


def _latest_row(city: str) -> WeatherData | None:
    return (
        WeatherData.objects.filter(city__iexact=city)
        .order_by("-timestamp", "-id")
        .first()
    )


def _db_fallback(city: str, *, reason: str) -> dict[str, Any] | None:
    row = _latest_row(city)
    if row is None:
        logger.warning("no data available city=%s reason=%s", city, reason)
        return None
    logger.warning(
        "serving database fallback city=%s reason=%s age_seconds=%s",
        city,
        reason,
        age_seconds(row.timestamp),
    )
    return snapshot_payload(row, SOURCE_DB_FALLBACK)


def _fetch_and_persist(
    city: str, *, create_tracked: bool = False
) -> tuple[WeatherData | None, bool, str | None]:
    try:
        observation = openweather.fetch_current(city)
    except openweather.CityNotFound as exc:
        cache.set(
            _error_key(city), "CityNotFound", settings.WEATHER_ERROR_CACHE_TTL_SECONDS
        )
        logger.info("city not found at provider city=%s error=%s", city, exc)
        return None, False, "city_not_found"
    except OpenWeatherError as exc:
        error_name = type(exc).__name__
        cache.set(
            _error_key(city), error_name, settings.WEATHER_ERROR_CACHE_TTL_SECONDS
        )
        logger.warning("provider failure city=%s error=%s", city, exc)
        return None, False, error_name
    except Exception:
        logger.exception("unexpected provider failure city=%s", city)
        return None, False, "unexpected_error"

    row, created = persist_observation(
        city,
        temperature=observation.temperature,
        humidity=observation.humidity,
        wind_speed=observation.wind_speed,
        observed_at=observation.observed_at,
    )
    if observation.latitude is not None and observation.longitude is not None:
        updated = TrackedCity.objects.filter(
            Q(city__iexact=row.city) | Q(city__iexact=city)
        ).update(
            latitude=observation.latitude,
            longitude=observation.longitude,
        )
        if updated == 0 and create_tracked:
            TrackedCity.objects.create(
                city=row.city,
                latitude=observation.latitude,
                longitude=observation.longitude,
            )

    cache.set(
        _snapshot_key(city),
        _row_to_cache(row),
        settings.WEATHER_FETCH_INTERVAL_SECONDS,
    )
    cache.delete(_error_key(city))
    return row, created, None


def get_snapshot(city: str) -> dict[str, Any] | None:
    city = normalize_city(city)

    cached = cache.get(_snapshot_key(city))
    if cached:
        return _hydrate(cached, SOURCE_CACHE)

    latest = _latest_row(city)
    window = settings.WEATHER_FETCH_INTERVAL_SECONDS
    if latest is not None and age_seconds(latest.timestamp) < window:
        remaining = max(1, window - age_seconds(latest.timestamp))
        cache.set(_snapshot_key(city), _row_to_cache(latest), remaining)
        return snapshot_payload(latest, SOURCE_CACHE)

    if not openweather.is_configured():
        return _db_fallback(city, reason="not_configured")

    error_marker = cache.get(_error_key(city))
    if error_marker:
        logger.info("negative cache hit city=%s marker=%s", city, error_marker)
        return _db_fallback(city, reason=f"cached_{error_marker}")

    row, created, error_reason = _fetch_and_persist(city, create_tracked=True)
    if row is None:
        return _db_fallback(city, reason=error_reason or "provider_error")

    return snapshot_payload(row, SOURCE_LIVE if created else SOURCE_CACHE)


def get_snapshots(cities: list[str]) -> list[dict[str, Any] | None]:
    return [get_snapshot(city) for city in cities]


def refresh_city(city: str) -> tuple[WeatherData | None, bool]:
    city = normalize_city(city)
    if not openweather.is_configured() or is_negatively_cached(city):
        return None, False
    row, created, _ = _fetch_and_persist(city)
    return row, created
