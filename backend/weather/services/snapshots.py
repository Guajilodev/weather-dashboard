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
from weather.services import open_meteo
from weather.services.open_meteo import OpenMeteoError
from weather.services.realtime import SOURCE_LIVE, broadcast_observation, snapshot_payload
from weather.validation import age_seconds, iso_z, normalize_city

logger = logging.getLogger("weather.snapshots")

SOURCE_CACHE = "cache"
SOURCE_DB_FALLBACK = "db_fallback"

_SNAPSHOT_PREFIX = "snapshot"
_ERROR_PREFIX = "error"
_FORECAST_PREFIX = "forecast_open_meteo"
_FORECAST_ERROR_PREFIX = "error_forecast"
_RECENT_PREFIX = "recent"
_RECENT_ERROR_PREFIX = "error_recent"

# S4: una ciudad se "completa" con las últimas horas del proveedor cuando tiene
# menos de esta cantidad de observaciones guardadas en la ventana.
MIN_WINDOW_OBSERVATIONS = 2


def _snapshot_key(city: str) -> str:
    return f"{_SNAPSHOT_PREFIX}:{city.casefold()}"


def _error_key(city: str) -> str:
    return f"{_ERROR_PREFIX}:{city.casefold()}"


def is_negatively_cached(city: str) -> bool:
    return bool(cache.get(_error_key(city)))


def _opt_str(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _row_to_cache(row: WeatherData) -> dict[str, Any]:
    return {
        "city": row.city,
        "temperature": str(row.temperature),
        "humidity": row.humidity,
        "wind_speed": str(row.wind_speed),
        "feels_like": _opt_str(row.feels_like),
        "pressure": _opt_str(row.pressure),
        "condition": row.condition,
        "timestamp": iso_z(row.timestamp),
    }


def _opt_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _hydrate(payload: dict[str, Any], source: str) -> dict[str, Any]:
    moment = datetime.fromisoformat(payload["timestamp"].replace("Z", "+00:00"))
    return {
        "city": payload["city"],
        "temperature": float(payload["temperature"]),
        "humidity": int(payload["humidity"]),
        "wind_speed": float(payload["wind_speed"]),
        # Defaults toleran entradas escritas antes de los campos nuevos.
        "feels_like": _opt_float(payload.get("feels_like")),
        "pressure": _opt_float(payload.get("pressure")),
        "condition": payload.get("condition") or "",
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
    feels_like: Decimal | float | None = None,
    pressure: Decimal | float | None = None,
    condition: str | None = None,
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
            feels_like=feels_like,
            pressure=pressure,
            condition=condition,
            timestamp=timestamp,
        )

    logger.info(
        "observation stored city=%s temperature=%s humidity=%s wind_speed=%s condition=%s",
        row.city,
        row.temperature,
        row.humidity,
        row.wind_speed,
        row.condition,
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
        observation = open_meteo.fetch_current(city)
    except open_meteo.CityNotFound as exc:
        cache.set(
            _error_key(city), "CityNotFound", settings.WEATHER_ERROR_CACHE_TTL_SECONDS
        )
        logger.info("city not found at provider city=%s error=%s", city, exc)
        return None, False, "city_not_found"
    except OpenMeteoError as exc:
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
        feels_like=observation.feels_like,
        pressure=observation.pressure,
        condition=observation.condition,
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
    if is_negatively_cached(city):
        return None, False
    row, created, _ = _fetch_and_persist(city)
    return row, created


def _serialize_slot(slot: open_meteo.ForecastSlot) -> dict[str, Any]:
    return {
        "timestamp": iso_z(slot.at),
        "date": slot.local_date.isoformat(),
        "temperature": float(slot.temperature),
        "humidity": slot.humidity,
        "wind_speed": float(slot.wind_speed),
        "precipitation_probability": slot.precipitation_probability,
        "condition": slot.condition,
    }


def get_forecast(city: str) -> list[dict[str, Any]]:
    """Pronóstico cacheado (shape interna compartida por dashboard y assistant).

    Devuelve `[]` si el proveedor falla; el fallo se negativi-cachea brevemente
    para no martillar la API, igual que las observaciones actuales.
    """
    city = normalize_city(city)
    key = f"{_FORECAST_PREFIX}:{city.casefold()}"
    error_key = f"{_FORECAST_ERROR_PREFIX}:{city.casefold()}"

    cached = cache.get(key)
    if cached is not None:
        return cached
    if cache.get(error_key):
        logger.info("forecast negative cache hit city=%s", city)
        return []

    try:
        slots = open_meteo.fetch_forecast(city)
    except OpenMeteoError as exc:
        cache.set(error_key, type(exc).__name__, settings.WEATHER_ERROR_CACHE_TTL_SECONDS)
        logger.warning("forecast failure city=%s error=%s", city, exc)
        return []
    except Exception:
        logger.exception("unexpected forecast failure city=%s", city)
        return []

    rows = [_serialize_slot(slot) for slot in slots]
    cache.set(key, rows, settings.WEATHER_FORECAST_CACHE_TTL_SECONDS)
    return rows


def get_recent_points(city: str, *, hours: int | None = None) -> list[dict[str, Any]]:
    """Últimas horas del proveedor para completar series cortas o huecos.

    Viven sólo en Redis (TTL = ventana de frescura) y nunca se insertan en
    `WeatherData`; el llamador las marca `estimated: true` en la respuesta.
    """
    city = normalize_city(city)
    target_hours = settings.WEATHER_RECENT_HOURS if hours is None else hours
    key = f"{_RECENT_PREFIX}:{city.casefold()}:{target_hours}"
    error_key = f"{_RECENT_ERROR_PREFIX}:{city.casefold()}"

    cached = cache.get(key)
    if cached is not None:
        return cached
    if cache.get(error_key):
        logger.info("recent hours negative cache hit city=%s", city)
        return []

    try:
        points = open_meteo.fetch_recent_hours(
            city, hours=target_hours
        )
    except OpenMeteoError as exc:
        cache.set(error_key, type(exc).__name__, settings.WEATHER_ERROR_CACHE_TTL_SECONDS)
        logger.warning("recent hours failure city=%s error=%s", city, exc)
        return []
    except Exception:
        logger.exception("unexpected recent hours failure city=%s", city)
        return []

    rows = [
        {
            "timestamp": iso_z(point.at),
            "temperature": round(float(point.temperature), 2),
            "humidity": round(float(point.humidity), 1),
            "wind_speed": round(float(point.wind_speed), 2),
        }
        for point in points
    ]
    cache.set(key, rows, settings.WEATHER_FETCH_INTERVAL_SECONDS)
    return rows
