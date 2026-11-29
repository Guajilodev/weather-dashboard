import logging
import math
import time
from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone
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


def _parse_payload(payload: dict[str, Any], city: str) -> Observation:
    parsed_at = datetime.now(tz=dt_timezone.utc)

    try:
        main = payload["main"]
        temperature = _quantize(main["temp"])
        humidity = int(main["humidity"])
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidProviderPayload("respuesta sin bloque 'main' utilizable") from exc

    wind = payload.get("wind")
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

    observed_at = parsed_at
    raw_dt = payload.get("dt")
    if isinstance(raw_dt, (int, float)) and not isinstance(raw_dt, bool):
        try:
            observed_at = datetime.fromtimestamp(raw_dt, tz=dt_timezone.utc)
        except (OverflowError, OSError, ValueError):
            observed_at = parsed_at

    return Observation(
        city=city,
        temperature=temperature,
        humidity=humidity,
        wind_speed=wind_speed,
        observed_at=observed_at,
    )


def is_configured() -> bool:
    return bool(settings.OPENWEATHER_API_KEY.strip())


def fetch_current(city: str) -> Observation:
    if not is_configured():
        raise OpenWeatherNotConfigured(
            "OPENWEATHER_API_KEY no está configurada; se usa el histórico de la base."
        )

    params = {
        "q": city,
        "appid": settings.OPENWEATHER_API_KEY,
        "units": settings.OPENWEATHER_UNITS,
    }

    last_error_name = "unknown"

    for attempt in range(1, _MAX_ATTEMPTS + 1):
        started = time.monotonic()
        try:
            response = _SESSION.get(
                settings.OPENWEATHER_BASE_URL,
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

        if attempt < _MAX_ATTEMPTS:
            time.sleep(_RETRY_BACKOFF_SECONDS)

    raise ProviderUnavailable(
        f"La API meteorológica no respondió para {city!r}: {last_error_name}"
    )
