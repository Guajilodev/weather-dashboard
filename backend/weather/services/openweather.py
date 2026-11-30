import logging
import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import requests
from django.conf import settings

logger = logging.getLogger("weather.openweather")

_MAX_ATTEMPTS = 2
_RETRY_BACKOFF_SECONDS = 0.4
_SESSION = requests.Session()


class OpenWeatherError(Exception):
    pass


class OpenWeatherNotConfigured(OpenWeatherError):
    pass


class CityNotFound(OpenWeatherError):
    pass


class ProviderUnavailable(OpenWeatherError):
    pass


class InvalidProviderPayload(OpenWeatherError):
    pass


@dataclass(frozen=True)
class Observation:
    city: str
    temperature: Decimal
    humidity: int
    wind_speed: Decimal
    observed_at: datetime
    latitude: float | None = None
    longitude: float | None = None


def _parse_coordinates(payload: dict[str, Any]) -> tuple[float | None, float | None]:
    coord = payload.get("coord")
    if not isinstance(coord, dict):
        return None, None
    raw_lat = coord.get("lat")
    raw_lon = coord.get("lon")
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


@dataclass(frozen=True)
class ForecastSlot:
    at: datetime
    temperature: Decimal
    humidity: int
    wind_speed: Decimal
    rain_probability: int
    description: str


@dataclass(frozen=True)
class CitySuggestion:
    name: str
    state: str
    country: str
    latitude: float
    longitude: float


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


def _parse_dt(
    raw_dt: Any, fallback: datetime, tz: dt_timezone = dt_timezone.utc
) -> datetime:
    if isinstance(raw_dt, (int, float)) and not isinstance(raw_dt, bool):
        try:
            return datetime.fromtimestamp(raw_dt, tz=tz)
        except (OverflowError, OSError, ValueError):
            return fallback
    return fallback


def _parse_metrics(item: dict[str, Any]) -> tuple[Decimal, int, Decimal]:
    try:
        main = item["main"]
        temperature = _quantize(main["temp"])
        humidity = int(main["humidity"])
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidProviderPayload("respuesta sin bloque 'main' utilizable") from exc

    wind = item.get("wind")
    if wind is None:
        wind = {}
    elif not isinstance(wind, dict):
        raise InvalidProviderPayload("bloque 'wind' inválido")
    wind_speed = _quantize(wind.get("speed", 0))

    if not -100 <= float(temperature) <= 100:
        raise InvalidProviderPayload(f"temperatura fuera de rango: {temperature}")
    if not 0 <= humidity <= 100:
        raise InvalidProviderPayload(f"humedad fuera de rango: {humidity}")
    if not 0 <= float(wind_speed) <= 999.99:
        raise InvalidProviderPayload(f"viento fuera de rango: {wind_speed}")

    return temperature, humidity, wind_speed


def _parse_payload(payload: dict[str, Any], city: str) -> Observation:
    parsed_at = datetime.now(tz=dt_timezone.utc)
    temperature, humidity, wind_speed = _parse_metrics(payload)
    observed_at = _parse_dt(payload.get("dt"), parsed_at)
    latitude, longitude = _parse_coordinates(payload)

    return Observation(
        city=city,
        temperature=temperature,
        humidity=humidity,
        wind_speed=wind_speed,
        observed_at=observed_at,
        latitude=latitude,
        longitude=longitude,
    )


def _parse_forecast(payload: dict[str, Any]) -> list[ForecastSlot]:
    items = payload.get("list")
    if not isinstance(items, list) or not items:
        raise InvalidProviderPayload("respuesta de pronóstico sin bloques")

    city_info = payload.get("city")
    raw_offset = city_info.get("timezone", 0) if isinstance(city_info, dict) else 0
    offset = (
        int(raw_offset)
        if isinstance(raw_offset, (int, float)) and not isinstance(raw_offset, bool)
        else 0
    )
    city_tz = dt_timezone(timedelta(seconds=offset))

    fallback = datetime.now(tz=city_tz)
    slots: list[ForecastSlot] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        temperature, humidity, wind_speed = _parse_metrics(item)
        raw_pop = item.get("pop", 0)
        pop = int(round(float(raw_pop) * 100)) if isinstance(raw_pop, (int, float)) and not isinstance(raw_pop, bool) else 0
        weather_entries = item.get("weather") or []
        description = ""
        if isinstance(weather_entries, list) and weather_entries and isinstance(weather_entries[0], dict):
            description = str(weather_entries[0].get("description") or "").strip()
        slots.append(
            ForecastSlot(
                at=_parse_dt(item.get("dt"), fallback, tz=city_tz),
                temperature=temperature,
                humidity=humidity,
                wind_speed=wind_speed,
                rain_probability=max(0, min(100, pop)),
                description=description,
            )
        )

    if not slots:
        raise InvalidProviderPayload("respuesta de pronóstico vacía")
    return slots


def is_configured() -> bool:
    return bool(settings.OPENWEATHER_API_KEY.strip())


def _request_json(url: str, params: dict[str, Any], city: str) -> tuple[Any, int, int]:
    if not is_configured():
        raise OpenWeatherNotConfigured(
            "OPENWEATHER_API_KEY no está configurada; se usa el histórico de la base."
        )

    last_error_name = "unknown"

    for attempt in range(1, _MAX_ATTEMPTS + 1):
        started = time.monotonic()
        try:
            response = _SESSION.get(
                url,
                params=params,
                timeout=settings.OPENWEATHER_TIMEOUT_SECONDS,
            )
        except requests.Timeout:
            last_error_name = "Timeout"
            logger.warning("openweather timeout city=%s attempt=%s", city, attempt)
        except requests.RequestException as exc:
            last_error_name = type(exc).__name__
            logger.warning(
                "openweather connection error city=%s attempt=%s error=%s",
                city,
                attempt,
                last_error_name,
            )
        else:
            elapsed_ms = int((time.monotonic() - started) * 1000)

            if response.status_code == 404:
                logger.info("openweather city not found city=%s", city)
                raise CityNotFound(f"La API meteorológica no reconoce la ciudad {city!r}.")

            if response.status_code in (401, 403):
                logger.error(
                    "openweather rejected credentials status=%s", response.status_code
                )
                raise OpenWeatherNotConfigured(
                    "La API meteorológica rechazó la credencial configurada."
                )

            if response.status_code == 429:
                logger.warning("openweather rate limited city=%s", city)
                raise ProviderUnavailable("La API meteorológica aplicó un límite de uso.")

            if response.status_code >= 500:
                last_error_name = f"HTTP {response.status_code}"
                logger.warning(
                    "openweather server error city=%s status=%s attempt=%s",
                    city,
                    response.status_code,
                    attempt,
                )
            elif not response.ok:
                logger.warning(
                    "openweather unexpected status city=%s status=%s",
                    city,
                    response.status_code,
                )
                raise ProviderUnavailable(
                    f"La API meteorológica respondió HTTP {response.status_code}."
                )
            else:
                try:
                    payload = response.json()
                except ValueError as exc:
                    raise InvalidProviderPayload("la respuesta no es JSON válido") from exc
                return payload, elapsed_ms, attempt

        if attempt < _MAX_ATTEMPTS:
            time.sleep(_RETRY_BACKOFF_SECONDS)

    raise ProviderUnavailable(
        f"La API meteorológica no respondió para {city!r}: {last_error_name}"
    )


def fetch_current(city: str) -> Observation:
    payload, elapsed_ms, attempt = _request_json(
        settings.OPENWEATHER_BASE_URL,
        {
            "q": city,
            "appid": settings.OPENWEATHER_API_KEY,
            "units": settings.OPENWEATHER_UNITS,
        },
        city,
    )
    observation = _parse_payload(payload, city)
    logger.info(
        "openweather ok city=%s temp=%s humidity=%s wind=%s elapsed_ms=%s attempt=%s",
        city,
        observation.temperature,
        observation.humidity,
        observation.wind_speed,
        elapsed_ms,
        attempt,
    )
    return observation


def fetch_forecast(city: str) -> list[ForecastSlot]:
    payload, elapsed_ms, attempt = _request_json(
        settings.OPENWEATHER_FORECAST_URL,
        {
            "q": city,
            "appid": settings.OPENWEATHER_API_KEY,
            "units": settings.OPENWEATHER_UNITS,
            "lang": "es",
        },
        city,
    )
    slots = _parse_forecast(payload)
    logger.info(
        "openweather forecast ok city=%s slots=%s elapsed_ms=%s attempt=%s",
        city,
        len(slots),
        elapsed_ms,
        attempt,
    )
    return slots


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
        lat, lon = _parse_coordinates(
            {"coord": {"lat": item.get("latitude"), "lon": item.get("longitude")}}
        )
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
    try:
        response = _SESSION.get(
            settings.GEOCODING_SEARCH_URL,
            params={
                "name": query,
                "count": limit * 2,
                "language": "es",
                "format": "json",
            },
            timeout=settings.OPENWEATHER_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        logger.warning("geocoding failed query=%s error=%s", query, type(exc).__name__)
        raise ProviderUnavailable("El servicio de búsqueda de ciudades no respondió.") from exc

    if not response.ok:
        raise ProviderUnavailable(f"El servicio de geocoding respondió HTTP {response.status_code}.")

    try:
        payload = response.json()
    except ValueError as exc:
        raise InvalidProviderPayload("respuesta de geocoding no es JSON válido") from exc

    results = _parse_suggestions(payload)[:limit]
    elapsed_ms = int((time.monotonic() - started) * 1000)
    logger.info(
        "geocoding ok query=%s results=%s elapsed_ms=%s",
        query,
        len(results),
        elapsed_ms,
    )
    return results
