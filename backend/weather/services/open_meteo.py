"""Open-Meteo provider client (S6).

Replaces the former OpenWeather service with the keyless Open-Meteo API:
current conditions, 5-day/3-hour forecast, last-hours hourly completion and
geocoding. Wind is requested in m/s (``wind_speed_unit=ms``), pressure in hPa
(``pressure_msl``) and temperatures in °C (API defaults). WMO ``weather_code``
values are mapped to short neutral-Spanish labels.

The degradation pattern is the one the old service used: bounded retries with
backoff, a shared session, explicit error types and timeouts from settings.
No API key exists for this provider.
"""

import logging
import math
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import requests
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError

from weather.validation import normalize_city

logger = logging.getLogger("weather.open_meteo")

_MAX_ATTEMPTS = 2
_RETRY_BACKOFF_SECONDS = 0.4
_SESSION = requests.Session()

RECENT_HOURS = 4
FORECAST_STEP_HOURS = 3
FORECAST_DAYS = 6  # días solicitados: garantizan ~5 días de slots desde ahora
FORECAST_SLOTS = 40  # 5 días * 8 pasos de 3 horas
MAX_PAST_DAYS = 92

UNKNOWN_CONDITION = "Desconocido"

# WMO weather code -> etiqueta corta en español neutro (contrato de unidades).
WEATHER_CODE_LABELS: dict[int, str] = {
    0: "Despejado",
    1: "Mayormente despejado",
    2: "Parcialmente nublado",
    3: "Cubierto",
    45: "Niebla",
    48: "Niebla con escarcha",
    51: "Llovizna ligera",
    53: "Llovizna",
    55: "Llovizna intensa",
    56: "Llovizna helada ligera",
    57: "Llovizna helada intensa",
    61: "Lluvia ligera",
    63: "Lluvia",
    65: "Lluvia intensa",
    66: "Lluvia helada ligera",
    67: "Lluvia helada intensa",
    71: "Nevada ligera",
    73: "Nevada",
    75: "Nevada intensa",
    77: "Grano de nieve",
    80: "Chubascos ligeros",
    81: "Chubascos",
    82: "Chubascos violentos",
    85: "Chubascos de nieve ligeros",
    86: "Chubascos de nieve",
    95: "Tormenta",
    96: "Tormenta con granizo",
    99: "Tormenta con granizo fuerte",
}


class OpenMeteoError(Exception):
    pass


class CityNotFound(OpenMeteoError):
    pass


class ProviderUnavailable(OpenMeteoError):
    pass


class InvalidProviderPayload(OpenMeteoError):
    pass


@dataclass(frozen=True)
class Observation:
    city: str
    temperature: Decimal
    humidity: int
    wind_speed: Decimal
    observed_at: datetime
    feels_like: Decimal | None = None
    pressure: Decimal | None = None
    condition: str = ""
    latitude: float | None = None
    longitude: float | None = None


@dataclass(frozen=True)
class ForecastSlot:
    at: datetime  # aware UTC
    local_date: date  # fecha en la zona de la ciudad, para agrupar por día
    temperature: Decimal
    humidity: int
    wind_speed: Decimal
    precipitation_probability: int
    condition: str


@dataclass(frozen=True)
class HourlyPoint:
    at: datetime  # aware UTC
    temperature: Decimal
    humidity: int
    wind_speed: Decimal


@dataclass(frozen=True)
class HourlyDetail:
    at: datetime  # aware UTC
    feels_like: Decimal | None = None
    pressure: Decimal | None = None
    condition: str | None = None


@dataclass(frozen=True)
class CitySuggestion:
    name: str
    state: str
    country: str
    latitude: float
    longitude: float


def weather_code_label(code: Any) -> str:
    if isinstance(code, bool) or not isinstance(code, int):
        return UNKNOWN_CONDITION
    return WEATHER_CODE_LABELS.get(code, UNKNOWN_CONDITION)


def _quantize(value: Any, places: str = "0.01") -> Decimal:
    if isinstance(value, bool):
        raise InvalidProviderPayload(f"valor numérico inválido: {value!r}")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise InvalidProviderPayload(f"valor numérico inválido: {value!r}") from exc
    if not math.isfinite(numeric):
        raise InvalidProviderPayload(f"valor numérico inválido: {value!r}")
    try:
        return Decimal(str(numeric)).quantize(Decimal(places))
    except InvalidOperation as exc:
        raise InvalidProviderPayload(f"valor numérico inválido: {value!r}") from exc


def _opt_quantize(value: Any, places: str = "0.01") -> Decimal | None:
    if value is None:
        return None
    return _quantize(value, places)


def _parse_coordinates(container: Any) -> tuple[float | None, float | None]:
    if not isinstance(container, dict):
        return None, None
    raw_lat = container.get("latitude")
    raw_lon = container.get("longitude")
    if isinstance(raw_lat, bool) or isinstance(raw_lon, bool):
        return None, None
    try:
        lat = float(raw_lat)
        lon = float(raw_lon)
    except (TypeError, ValueError):
        return None, None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None, None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None, None
    return round(lat, 4), round(lon, 4)


def _offset_seconds(payload: dict[str, Any]) -> int:
    raw = payload.get("utc_offset_seconds")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return 0
    if not math.isfinite(float(raw)):
        return 0
    return int(raw)


def _parse_local(raw_time: Any) -> datetime | None:
    if not isinstance(raw_time, str) or not raw_time.strip():
        return None
    try:
        moment = datetime.fromisoformat(raw_time)
    except ValueError:
        return None
    if moment.tzinfo is not None:
        return None
    return moment


def _to_utc(moment: datetime, offset_seconds: int) -> datetime:
    return (moment - timedelta(seconds=offset_seconds)).replace(tzinfo=dt_timezone.utc)


def _hourly_rows(payload: Any) -> list[tuple[datetime, int, dict[str, Any]]]:
    """(naive local time, hora local entera, valores) por fila horaria usable."""
    if not isinstance(payload, dict):
        raise InvalidProviderPayload("respuesta de Open-Meteo sin objeto utilizable")
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict):
        raise InvalidProviderPayload("respuesta de Open-Meteo sin bloque 'hourly'")
    times = hourly.get("time")
    if not isinstance(times, list) or not times:
        raise InvalidProviderPayload("respuesta horaria sin filas")

    offset = _offset_seconds(payload)
    rows: list[tuple[datetime, int, dict[str, Any]]] = []
    for index, raw_time in enumerate(times):
        local = _parse_local(raw_time)
        if local is None:
            continue
        values = {
            key: (source[index] if isinstance(source, list) and index < len(source) else None)
            for key, source in hourly.items()
            if key != "time"
        }
        rows.append((local, local.hour, values | {"_utc": _to_utc(local, offset)}))
    return rows


def _request_json(url: str, params: dict[str, Any], subject: str) -> Any:
    last_error_name = "unknown"

    for attempt in range(1, _MAX_ATTEMPTS + 1):
        started = time.monotonic()
        try:
            response = _SESSION.get(
                url,
                params=params,
                timeout=settings.OPEN_METEO_TIMEOUT_SECONDS,
            )
        except requests.Timeout:
            last_error_name = "Timeout"
            logger.warning("open_meteo timeout subject=%s attempt=%s", subject, attempt)
        except requests.RequestException as exc:
            last_error_name = type(exc).__name__
            logger.warning(
                "open_meteo connection error subject=%s attempt=%s error=%s",
                subject,
                attempt,
                last_error_name,
            )
        else:
            elapsed_ms = int((time.monotonic() - started) * 1000)

            if response.status_code == 404:
                logger.info("open_meteo not found subject=%s", subject)
                raise CityNotFound(f"Open-Meteo no reconoce {subject!r}.")

            if response.status_code == 429:
                logger.warning("open_meteo rate limited subject=%s", subject)
                raise ProviderUnavailable("Open-Meteo aplicó un límite de uso.")

            if response.status_code >= 500:
                last_error_name = f"HTTP {response.status_code}"
                logger.warning(
                    "open_meteo server error subject=%s status=%s attempt=%s",
                    subject,
                    response.status_code,
                    attempt,
                )
            elif not response.ok:
                logger.warning(
                    "open_meteo unexpected status subject=%s status=%s",
                    subject,
                    response.status_code,
                )
                raise ProviderUnavailable(
                    f"Open-Meteo respondió HTTP {response.status_code}."
                )
            else:
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise InvalidProviderPayload("la respuesta no es JSON válido") from exc
                logger.debug(
                    "open_meteo ok subject=%s elapsed_ms=%s attempt=%s",
                    subject,
                    elapsed_ms,
                    attempt,
                )
                return payload

        if attempt < _MAX_ATTEMPTS:
            time.sleep(_RETRY_BACKOFF_SECONDS)

    raise ProviderUnavailable(f"Open-Meteo no respondió para {subject!r}: {last_error_name}")


def geocode(city: str) -> tuple[float, float, str]:
    """(latitud, longitud, nombre canónico) resuelto por el geocoder de Open-Meteo."""
    try:
        city = normalize_city(city)
    except ValidationError as exc:
        raise CityNotFound(f"Nombre de ciudad inválido: {city!r}") from exc

    key = f"geo:{city.casefold()}"
    cached = cache.get(key)
    if cached is not None:
        return cached

    payload = _request_json(
        settings.GEOCODING_SEARCH_URL,
        {"name": city, "count": 5, "language": "es", "format": "json"},
        city,
    )
    items = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise InvalidProviderPayload("respuesta de geocoding inválida")

    for item in items:
        if not isinstance(item, dict):
            continue
        raw_name = item.get("name")
        lat, lon = _parse_coordinates(item)
        if lat is None or lon is None or not isinstance(raw_name, str) or not raw_name.strip():
            continue
        resolved = (lat, lon, raw_name.strip())
        cache.set(key, resolved, settings.WEATHER_GEOCODING_CACHE_TTL_SECONDS)
        return resolved

    raise CityNotFound(f"Open-Meteo no reconoce la ciudad {city!r}.")


def fetch_current(city: str) -> Observation:
    latitude, longitude, _ = geocode(city)
    payload = _request_json(
        settings.OPEN_METEO_BASE_URL,
        {
            "latitude": latitude,
            "longitude": longitude,
            "current": (
                "temperature_2m,relative_humidity_2m,apparent_temperature,"
                "pressure_msl,weather_code,wind_speed_10m"
            ),
            "timezone": "auto",
            "wind_speed_unit": "ms",
        },
        city,
    )

    if not isinstance(payload, dict):
        raise InvalidProviderPayload("respuesta de Open-Meteo sin objeto utilizable")
    current = payload.get("current")
    if not isinstance(current, dict):
        raise InvalidProviderPayload("respuesta sin bloque 'current' utilizable")

    temperature = _quantize(current.get("temperature_2m"))
    humidity_raw = current.get("relative_humidity_2m")
    if humidity_raw is None:
        raise InvalidProviderPayload("respuesta sin 'relative_humidity_2m'")
    humidity = int(humidity_raw)
    wind_speed = _opt_quantize(current.get("wind_speed_10m")) or Decimal("0.00")
    feels_like = _opt_quantize(current.get("apparent_temperature"))
    pressure = _opt_quantize(current.get("pressure_msl"))

    if not -100 <= float(temperature) <= 100:
        raise InvalidProviderPayload(f"temperatura fuera de rango: {temperature}")
    if not 0 <= humidity <= 100:
        raise InvalidProviderPayload(f"humedad fuera de rango: {humidity}")
    if not 0 <= float(wind_speed) <= 180:
        raise InvalidProviderPayload(f"viento fuera de rango: {wind_speed}")
    if pressure is not None and not 500 <= float(pressure) <= 1100:
        raise InvalidProviderPayload(f"presión fuera de rango: {pressure}")

    parsed_at = datetime.now(tz=dt_timezone.utc)
    observed_at = _to_utc(
        _parse_local(current.get("time")) or parsed_at.replace(microsecond=0),
        _offset_seconds(payload),
    )

    lat, lon = _parse_coordinates(payload)
    logger.info(
        "open_meteo ok city=%s temp=%s feels=%s pressure=%s humidity=%s wind=%s",
        city,
        temperature,
        feels_like,
        pressure,
        humidity,
        wind_speed,
    )
    return Observation(
        city=city,
        temperature=temperature,
        humidity=humidity,
        wind_speed=wind_speed,
        observed_at=observed_at,
        feels_like=feels_like,
        pressure=pressure,
        condition=weather_code_label(current.get("weather_code")),
        latitude=lat if lat is not None else latitude,
        longitude=lon if lon is not None else longitude,
    )


def fetch_forecast(city: str, *, now: datetime | None = None) -> list[ForecastSlot]:
    """Próximos 5 días en pasos de 3 horas (hora local de la ciudad)."""
    moment = now or datetime.now(tz=dt_timezone.utc)
    latitude, longitude, _ = geocode(city)
    payload = _request_json(
        settings.OPEN_METEO_BASE_URL,
        {
            "latitude": latitude,
            "longitude": longitude,
            "hourly": (
                "temperature_2m,relative_humidity_2m,wind_speed_10m,"
                "precipitation_probability,weather_code"
            ),
            "forecast_days": FORECAST_DAYS,
            "timezone": "auto",
            "wind_speed_unit": "ms",
        },
        city,
    )

    slots: list[ForecastSlot] = []
    for local, local_hour, values in _hourly_rows(payload):
        if local.minute != 0 or local_hour % FORECAST_STEP_HOURS != 0:
            continue
        at: datetime = values["_utc"]
        if at <= moment:
            continue
        temperature = _opt_quantize(values.get("temperature_2m"))
        humidity_raw = values.get("relative_humidity_2m")
        wind_speed = _opt_quantize(values.get("wind_speed_10m"))
        if temperature is None or wind_speed is None or humidity_raw is None:
            continue
        slots.append(
            ForecastSlot(
                at=at,
                local_date=local.date(),
                temperature=temperature,
                humidity=int(humidity_raw),
                wind_speed=wind_speed,
                precipitation_probability=_probability(values.get("precipitation_probability")),
                condition=weather_code_label(values.get("weather_code")),
            )
        )
        if len(slots) >= FORECAST_SLOTS:
            break

    if not slots:
        raise InvalidProviderPayload("respuesta de pronóstico sin filas futuras")
    logger.info("open_meteo forecast ok city=%s slots=%s", city, len(slots))
    return slots


def fetch_recent_hours(
    city: str, *, hours: int = RECENT_HOURS, now: datetime | None = None
) -> list[HourlyPoint]:
    """Últimas `hours` horas cerradas, para completar series cortas (S4)."""
    moment = now or datetime.now(tz=dt_timezone.utc)
    latitude, longitude, _ = geocode(city)
    payload = _request_json(
        settings.OPEN_METEO_BASE_URL,
        {
            "latitude": latitude,
            "longitude": longitude,
            "hourly": "temperature_2m,relative_humidity_2m,wind_speed_10m",
            "past_days": 2,
            "forecast_days": 2,
            "timezone": "auto",
            "wind_speed_unit": "ms",
        },
        city,
    )

    window_start = moment - timedelta(hours=hours)
    points: list[HourlyPoint] = []
    for _local, _hour, values in _hourly_rows(payload):
        at: datetime = values["_utc"]
        if not (window_start < at <= moment):
            continue
        temperature = _opt_quantize(values.get("temperature_2m"))
        humidity_raw = values.get("relative_humidity_2m")
        wind_speed = _opt_quantize(values.get("wind_speed_10m"))
        if temperature is None or wind_speed is None or humidity_raw is None:
            continue
        points.append(
            HourlyPoint(
                at=at,
                temperature=temperature,
                humidity=int(humidity_raw),
                wind_speed=wind_speed,
            )
        )
    return points


def fetch_hourly_details(
    city: str, *, since: datetime, now: datetime | None = None
) -> list[HourlyDetail]:
    """Valores horarios reales (apparent_temperature, pressure_msl, weather_code)
    cubriendo desde `since` hasta ahora, para el backfill de filas existentes (S5)."""
    moment = now or datetime.now(tz=dt_timezone.utc)
    latitude, longitude, _ = geocode(city)
    elapsed_days = int((moment - since).total_seconds() // 86400) + 2
    past_days = min(max(elapsed_days, 1), MAX_PAST_DAYS)
    payload = _request_json(
        settings.OPEN_METEO_BASE_URL,
        {
            "latitude": latitude,
            "longitude": longitude,
            "hourly": "apparent_temperature,pressure_msl,weather_code",
            "past_days": past_days,
            "forecast_days": 1,
            "timezone": "auto",
        },
        city,
    )

    details: list[HourlyDetail] = []
    for _local, _hour, values in _hourly_rows(payload):
        code = values.get("weather_code")
        details.append(
            HourlyDetail(
                at=values["_utc"],
                feels_like=_opt_quantize(values.get("apparent_temperature")),
                pressure=_opt_quantize(values.get("pressure_msl")),
                condition=weather_code_label(code) if code is not None else None,
            )
        )

    details.sort(key=lambda detail: detail.at)
    logger.info("open_meteo details ok city=%s rows=%s", city, len(details))
    return details


def _probability(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if not math.isfinite(float(value)):
        return 0
    return max(0, min(100, int(round(float(value)))))


def _parse_suggestions(payload: Any) -> list[CitySuggestion]:
    if not isinstance(payload, dict):
        raise InvalidProviderPayload("respuesta de geocoding inválida")

    items = payload.get("results") or []
    if not isinstance(items, list):
        raise InvalidProviderPayload("respuesta de geocoding inválida")

    suggestions: list[CitySuggestion] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_name = item.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            continue
        lat, lon = _parse_coordinates(item)
        if lat is None or lon is None:
            continue
        name = raw_name.strip()
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        state = str(item.get("admin1") or "").strip()
        country = str(item.get("country_code") or item.get("country") or "").strip()
        suggestions.append(
            CitySuggestion(
                name=name,
                state=state,
                country=country,
                latitude=lat,
                longitude=lon,
            )
        )
    return suggestions


def search_cities(query: str, *, limit: int = 6) -> list[CitySuggestion]:
    started = time.monotonic()
    payload = _request_json(
        settings.GEOCODING_SEARCH_URL,
        {"name": query, "count": limit * 2, "language": "es", "format": "json"},
        query,
    )
    results = _parse_suggestions(payload)[:limit]
    elapsed_ms = int((time.monotonic() - started) * 1000)
    logger.info(
        "open_meteo geocoding ok query=%s results=%s elapsed_ms=%s",
        query,
        len(results),
        elapsed_ms,
    )
    return results
