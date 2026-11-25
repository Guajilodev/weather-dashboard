"""Input validation shared by HTTP endpoints and agent tools.

Everything that reaches the database or the external API passes through this
module first. Keeping the rules in one place means an endpoint cannot be more
permissive than an agent tool, or vice versa.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timezone as dt_timezone
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone

_WHITESPACE = re.compile(r"\s+")
# Anchored, allow-listed character class. No quotes, no semicolons, no comment
# markers: an invalid city never becomes part of a query in the first place.
_CITY_RE = re.compile(settings.WEATHER_CITY_PATTERN)

MAX_CITY_LENGTH = settings.WEATHER_CITY_MAX_LENGTH


def normalize_city(raw: Any) -> str:
    """Collapse whitespace and strip. Raises ValidationError on anything unusable."""
    if not isinstance(raw, str):
        raise ValidationError("La ciudad debe ser texto.")

    city = _WHITESPACE.sub(" ", raw).strip()

    if not city:
        raise ValidationError("La ciudad no puede estar vacía.")
    if len(city) > MAX_CITY_LENGTH:
        raise ValidationError(f"La ciudad no puede superar {MAX_CITY_LENGTH} caracteres.")
    if not _CITY_RE.match(city):
        raise ValidationError(
            "La ciudad contiene caracteres no permitidos. Usá letras, números, "
            "espacios, puntos, guiones o apóstrofes."
        )
    return city


def normalize_city_list(raw: str | None, *, limit: int | None = None) -> list[str]:
    """Parse a comma separated city list, preserving order and dropping duplicates."""
    if not raw:
        return []

    limit = limit or settings.WEATHER_MAX_CITIES_PER_REQUEST
    cities: list[str] = []
    for chunk in raw.split(","):
        if not chunk.strip():
            continue
        city = normalize_city(chunk)
        if city not in cities:
            cities.append(city)

    if not cities:
        raise ValidationError("Indicá al menos una ciudad.")
    if len(cities) > limit:
        raise ValidationError(f"Se permiten como máximo {limit} ciudades por pedido.")
    return cities


def parse_date_param(raw: str | None, *, field: str) -> date | None:
    """Parse an ISO-8601 date (YYYY-MM-DD). Returns None when the value is empty."""
    if raw is None or not str(raw).strip():
        return None
    try:
        return date.fromisoformat(str(raw).strip())
    except ValueError as exc:
        raise ValidationError(f"{field} debe tener formato AAAA-MM-DD.") from exc


def to_aware_start(value: date) -> datetime:
    """Midnight UTC for a calendar date, used as an inclusive lower bound."""
    return datetime.combine(value, time.min, tzinfo=dt_timezone.utc)


def to_aware_end(value: date) -> datetime:
    """Last microsecond of a calendar date, used as an inclusive upper bound."""
    return datetime.combine(value, time.max, tzinfo=dt_timezone.utc)


def iso_z(moment: datetime) -> str:
    """ISO-8601 in UTC with a Z suffix, which is what the client parses."""
    return moment.astimezone(dt_timezone.utc).isoformat().replace("+00:00", "Z")


def age_seconds(moment: datetime, *, now: datetime | None = None) -> int:
    now = now or timezone.now()
    return max(0, int((now - moment).total_seconds()))
