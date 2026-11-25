"""Client for the external weather provider.

The whole point of this module is that it fails loudly and quickly, in ways the
caller can reason about. It never returns partially-filled data: either the
payload is complete and sane, or it raises OpenWeatherError and the caller falls
back to the database.

Failure taxonomy the rest of the app relies on:

* OpenWeatherNotConfigured -- no API key. Not an incident: the app is designed
  to run without one, serving history from the database.
* CityNotFound            -- the provider does not know that city (HTTP 404).
  Cached as a negative result so it does not burn quota on every refresh.
* ProviderUnavailable     -- timeouts, connection errors, 5xx, rate limits.
* InvalidProviderPayload  -- 2xx with data we cannot trust (missing or
  impossible values). Treated as an outage, never silently coerced.
"""

from __future__ import annotations

import logging
import time as time_module
from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone
from decimal import Decimal, InvalidOperation

import requests
from django.conf import settings

logger = logging.getLogger("weather.openweather")

# One retry, only for transient failures. Retrying a 404 or a 401 is pointless
# and retrying a 429 makes things worse.
_MAX_ATTEMPTS = 2
_RETRY_BACKOFF_SECONDS = 0.4


class OpenWeatherError(Exception):
    """Base class for every reason the provider could not be used."""


class OpenWeatherNotConfigured(OpenWeatherError):
    """No API key configured."""


class CityNotFound(OpenWeatherError):
    """The provider does not know the requested city."""


class ProviderUnavailable(OpenWeatherError):
    """Timeouts, connection problems, 5xx or rate limiting."""


class InvalidProviderPayload(OpenWeatherError):
    """A 2xx response whose content cannot be trusted."""


@dataclass(frozen=True)
class Observation:
    """A validated current-weather reading."""

    city: str
    temperature: Decimal
    humidity: int
    wind_speed: Decimal
    observed_at: datetime


def _quantize(value: float | Decimal, places: str = "0.01") -> Decimal:
    try:
        return Decimal(str(value)).quantize(Decimal(places))
    except (InvalidOperation, ValueError) as exc:
        raise InvalidProviderPayload(f"valor numérico inválido: {value!r}") from exc


def _parse_payload(payload: dict, city: str) -> Observation:
    parsed_at = datetime.now(tz=dt_timezone.utc)

    try:
        main = payload["main"]
        temperature = _quantize(main["temp"])
        humidity = int(main["humidity"])
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidProviderPayload("respuesta sin bloque 'main' utilizable") from exc

    wind = payload.get("wind") or {}
    wind_speed = _quantize(wind.get("speed", 0))

    if not -100 <= float(temperature) <= 100:
        raise InvalidProviderPayload(f"temperatura fuera de rango: {temperature}")
    if not 0 <= humidity <= 100:
        raise InvalidProviderPayload(f"humedad fuera de rango: {humidity}")
    if float(wind_speed) < 0:
        raise InvalidProviderPayload(f"viento negativo: {wind_speed}")

    # `dt` is the provider's measurement instant. Fall back to our clock when it
    # is absent rather than dropping an otherwise usable reading.
    observed_at = parsed_at
    raw_dt = payload.get("dt")
    if isinstance(raw_dt, (int, float)):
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
    """Fetch the current weather for `city`.

    Raises a subclass of OpenWeatherError on every failure path.
    """
    if not is_configured():
        raise OpenWeatherNotConfigured(
            "OPENWEATHER_API_KEY no está configurada; se usa el histórico de la base."
        )

    params = {
        "q": city,
        "appid": settings.OPENWEATHER_API_KEY,
        "units": settings.OPENWEATHER_UNITS,
        "lang": settings.OPENWEATHER_LANG,
    }

    last_error: Exception | None = None

    for attempt in range(1, _MAX_ATTEMPTS + 1):
        started = time_module.monotonic()
        try:
            response = requests.get(
                settings.OPENWEATHER_BASE_URL,
                params=params,
                timeout=settings.OPENWEATHER_TIMEOUT_SECONDS,
            )
        except requests.Timeout as exc:
            last_error = exc
            logger.warning("openweather timeout city=%s attempt=%s", city, attempt)
        except requests.RequestException as exc:
            last_error = exc
            logger.warning(
                "openweather connection error city=%s attempt=%s error=%s",
                city,
                attempt,
                exc,
            )
        else:
            elapsed_ms = int((time_module.monotonic() - started) * 1000)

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
                last_error = ProviderUnavailable(f"HTTP {response.status_code}")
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
            time_module.sleep(_RETRY_BACKOFF_SECONDS)

    raise ProviderUnavailable(
        f"La API meteorológica no respondió para {city!r}: {last_error}"
    )
