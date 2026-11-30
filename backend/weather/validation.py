import re
from datetime import date, datetime, time, timezone as dt_timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone

_WHITESPACE = re.compile(r"\s+")


def normalize_city(raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValidationError("La ciudad debe ser texto.")

    city = _WHITESPACE.sub(" ", raw).strip()
    max_length = settings.WEATHER_CITY_MAX_LENGTH

    if not city:
        raise ValidationError("La ciudad no puede estar vacía.")
    if len(city) > max_length:
        raise ValidationError(f"La ciudad no puede superar {max_length} caracteres.")
    if not re.match(settings.WEATHER_CITY_PATTERN, city):
        raise ValidationError(
            "La ciudad contiene caracteres no permitidos. Usa letras, números, "
            "espacios, puntos, guiones o apóstrofes."
        )
    return city


def normalize_city_list(raw: str | None, *, limit: int | None = None) -> list[str]:
    if not raw:
        return []

    max_cities = settings.WEATHER_MAX_CITIES_PER_REQUEST if limit is None else limit
    cities: list[str] = []
    seen: set[str] = set()
    for chunk in raw.split(","):
        if not chunk.strip():
            continue
        city = normalize_city(chunk)
        key = city.casefold()
        if key not in seen:
            seen.add(key)
            cities.append(city)

    if not cities:
        raise ValidationError("Indica al menos una ciudad.")
    if len(cities) > max_cities:
        raise ValidationError(f"Se permiten como máximo {max_cities} ciudades por consulta.")
    return cities


_DATE_FIELD_LABELS = {"from": "La fecha inicial", "to": "La fecha final"}


def parse_date_param(raw: str | None, *, field: str) -> date | None:
    if raw is None or not str(raw).strip():
        return None
    try:
        return date.fromisoformat(str(raw).strip())
    except ValueError as exc:
        label = _DATE_FIELD_LABELS.get(field, "La fecha")
        raise ValidationError(f"{label} debe tener formato AAAA-MM-DD.") from exc


def parse_timezone(raw: str | None) -> ZoneInfo:
    if raw is None or not str(raw).strip():
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(str(raw).strip())
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValidationError("La zona horaria no es válida.") from exc


def to_aware_start(value: date, tz: tzinfo = dt_timezone.utc) -> datetime:
    return datetime.combine(value, time.min, tzinfo=tz).astimezone(dt_timezone.utc)


def to_aware_end(value: date, tz: tzinfo = dt_timezone.utc) -> datetime:
    return datetime.combine(value, time.max, tzinfo=tz).astimezone(dt_timezone.utc)


def iso_z(moment: datetime) -> str:
    return moment.astimezone(dt_timezone.utc).isoformat().replace("+00:00", "Z")


def age_seconds(moment: datetime) -> int:
    return max(0, int((timezone.now() - moment).total_seconds()))
