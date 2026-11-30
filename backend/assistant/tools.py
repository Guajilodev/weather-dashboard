import json
import logging
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timezone as dt_timezone, tzinfo
from typing import Any, Literal

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Avg, Count, Max, Min, QuerySet
from django.db.models.functions import Upper
from django.utils import timezone
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError as PydanticValidationError,
    model_validator,
)

from weather.models import WeatherData
from weather.services import openweather
from weather.validation import (
    iso_z,
    normalize_city,
    to_aware_end,
    to_aware_start,
)

logger = logging.getLogger("assistant.tools")

METRIC_UNITS: dict[str, str] = {
    "temperature": "°C",
    "humidity": "%",
    "wind_speed": "m/s",
}

_FORECAST_CACHE_PREFIX = "forecast"


class _DateRangeArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date_from: date | None = Field(
        default=None, description="Fecha inicial inclusive en formato AAAA-MM-DD."
    )
    date_to: date | None = Field(
        default=None, description="Fecha final inclusive en formato AAAA-MM-DD."
    )

    @model_validator(mode="after")
    def validate_date_range(self) -> "_DateRangeArgs":
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from no puede ser posterior a date_to.")
        return self


class ConsultarClimaArgs(_DateRangeArgs):
    city: str | None = Field(
        default=None,
        description="Nombre de la ciudad, por ejemplo 'Madrid'. Si falta, la tool lo indica.",
    )
    limit: int = Field(
        default=10, ge=1, le=50, description="Cantidad máxima de filas a devolver (por defecto 10)."
    )


class CalcularEstadisticaArgs(_DateRangeArgs):
    city: str = Field(description="Nombre de la ciudad.")
    metric: Literal["temperature", "humidity", "wind_speed"] = Field(
        description="Métrica a agregar."
    )
    aggregation: Literal["avg", "min", "max"] = Field(
        description="Operación de agregación."
    )


class CompararCiudadesArgs(_DateRangeArgs):
    cities: list[str] = Field(
        min_length=2,
        max_length=6,
        description="Lista de 2 a 6 ciudades a comparar.",
    )
    metric: Literal["temperature", "humidity", "wind_speed"] = Field(
        description="Métrica a comparar."
    )
    aggregation: Literal["avg", "min", "max"] = Field(
        default="avg", description="Operación de agregación (por defecto 'avg')."
    )


class ConsultarPronosticoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str | None = Field(
        default=None,
        description="Nombre de la ciudad para consultar el pronóstico.",
    )
    days: int = Field(
        default=3,
        ge=1,
        le=5,
        description="Cantidad de días de pronóstico a incluir (1 a 5, por defecto 3).",
    )


@dataclass
class ToolResult:
    name: str
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    count: int = 0
    filters: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    requires_clarification: bool = False
    detail: str = ""
    latency_ms: int = 0

    def to_model_payload(self) -> str:
        payload: dict[str, Any] = {
            "ok": self.ok,
            "tool": self.name,
            "filters": self.filters,
            "row_count": self.count,
            "data": dict(self.data),
        }
        if self.error:
            payload["error"] = self.error
        if self.detail:
            payload["detail"] = self.detail
        if self.requires_clarification:
            payload["requires_clarification"] = True

        limit = settings.AGENT_TOOL_PAYLOAD_MAX_CHARS
        text = json.dumps(payload, ensure_ascii=False, default=str)
        if len(text) <= limit:
            return text

        rows = list(payload["data"].get("rows") or [])
        while rows and len(text) > limit:
            rows.pop()
            payload["data"]["rows"] = rows
            payload["data"]["returned"] = len(rows)
            payload["truncated"] = True
            text = json.dumps(payload, ensure_ascii=False, default=str)

        if len(text) > limit:
            compact = {
                "ok": self.ok,
                "tool": self.name,
                "row_count": self.count,
                "truncated": True,
            }
            if self.error:
                compact["error"] = self.error
            text = json.dumps(compact, ensure_ascii=False, default=str)
        return text

    def to_summary(self) -> dict[str, Any]:
        summary: dict[str, Any] = {"filters": self.filters, "row_count": self.count}
        if self.error:
            summary["error"] = self.error
        if self.requires_clarification:
            summary["requires_clarification"] = True
        if "value" in self.data:
            summary["value"] = self.data["value"]
            if "unit" in self.data:
                summary["unit"] = self.data["unit"]
        if self.data.get("rows"):
            summary["sample_rows"] = self.data["rows"][:3]
        return summary


def _row_payload(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "city": row["city"],
        "temperature": float(row["temperature"]),
        "humidity": row["humidity"],
        "wind_speed": float(row["wind_speed"]),
        "timestamp": iso_z(row["timestamp"]),
    }


def _validation_failure(name: str, detail: str) -> ToolResult:
    return ToolResult(
        name=name,
        ok=False,
        error="invalid_arguments",
        detail=detail,
    )


def _apply_date_filters(
    queryset: QuerySet[WeatherData],
    date_from: date | None,
    date_to: date | None,
    *,
    tz: tzinfo = dt_timezone.utc,
) -> QuerySet[WeatherData]:
    if date_from:
        queryset = queryset.filter(timestamp__gte=to_aware_start(date_from, tz))
    if date_to:
        queryset = queryset.filter(timestamp__lte=to_aware_end(date_to, tz))
    return queryset


def _filters_dict(
    city: str | None, date_from: date | None, date_to: date | None
) -> dict[str, Any]:
    return {
        "city": city,
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
    }


def consultar_clima(
    raw_args: dict[str, Any], *, tz: tzinfo = dt_timezone.utc
) -> ToolResult:
    started = time.monotonic()
    name = "consultar_clima"

    try:
        args = ConsultarClimaArgs.model_validate(raw_args or {})
    except PydanticValidationError as exc:
        return _validation_failure(name, exc.errors()[0].get("msg", "argumentos inválidos"))

    if not args.city:
        return ToolResult(
            name=name,
            ok=False,
            error="missing_city",
            detail="Falta la ciudad para poder consultar.",
            requires_clarification=True,
            filters={"city": None},
            latency_ms=int((time.monotonic() - started) * 1000),
        )

    try:
        city = normalize_city(args.city)
    except DjangoValidationError as exc:
        return _validation_failure(name, "; ".join(exc.messages))

    queryset = _apply_date_filters(
        WeatherData.objects.filter(city__iexact=city),
        args.date_from,
        args.date_to,
        tz=tz,
    )
    total = queryset.count()

    rows = [
        _row_payload(row)
        for row in queryset.order_by("-timestamp", "-id").values(
            "id", "city", "temperature", "humidity", "wind_speed", "timestamp"
        )[: args.limit]
    ]

    if total == 0 and openweather.is_configured():
        today_local = timezone.now().astimezone(tz).date()
        is_past_only = args.date_to is not None and args.date_to < today_local
        if not is_past_only:
            try:
                live = openweather.fetch_current(city)
            except openweather.OpenWeatherError:
                live = None
            if live is not None:
                live_row = {
                    "city": live.city,
                    "temperature": float(live.temperature),
                    "humidity": live.humidity,
                    "wind_speed": float(live.wind_speed),
                    "timestamp": iso_z(live.observed_at),
                }
                elapsed = int((time.monotonic() - started) * 1000)
                return ToolResult(
                    name=name,
                    ok=True,
                    data={
                        "rows": [live_row],
                        "returned": 1,
                        "total_matching": 1,
                        "source": "live_openweather",
                        "note": "No había histórico guardado para esta ciudad; lectura actual obtenida en vivo desde OpenWeather.",
                    },
                    count=1,
                    filters=_filters_dict(city, args.date_from, args.date_to),
                    latency_ms=elapsed,
                )

    elapsed = int((time.monotonic() - started) * 1000)
    logger.info(
        "tool=%s city=%s from=%s to=%s total=%s returned=%s elapsed_ms=%s",
        name,
        city,
        args.date_from,
        args.date_to,
        total,
        len(rows),
        elapsed,
    )

    return ToolResult(
        name=name,
        ok=True,
        data={"rows": rows, "returned": len(rows), "total_matching": total},
        count=total,
        filters=_filters_dict(city, args.date_from, args.date_to),
        latency_ms=elapsed,
    )


_AGGREGATIONS: dict[str, Callable[[str], Any]] = {
    "avg": Avg,
    "min": Min,
    "max": Max,
}


def calcular_estadistica(
    raw_args: dict[str, Any], *, tz: tzinfo = dt_timezone.utc
) -> ToolResult:
    started = time.monotonic()
    name = "calcular_estadistica"

    try:
        args = CalcularEstadisticaArgs.model_validate(raw_args or {})
    except PydanticValidationError as exc:
        return _validation_failure(name, exc.errors()[0].get("msg", "argumentos inválidos"))

    try:
        city = normalize_city(args.city)
    except DjangoValidationError as exc:
        return _validation_failure(name, "; ".join(exc.messages))

    aggregator = _AGGREGATIONS[args.aggregation]
    queryset = _apply_date_filters(
        WeatherData.objects.filter(city__iexact=city),
        args.date_from,
        args.date_to,
        tz=tz,
    )
    result = queryset.aggregate(value=aggregator(args.metric), samples=Count("id"))

    samples = int(result["samples"] or 0)
    elapsed = int((time.monotonic() - started) * 1000)

    filters = _filters_dict(city, args.date_from, args.date_to)
    filters["metric"] = args.metric
    filters["aggregation"] = args.aggregation

    if samples == 0 or result["value"] is None:
        logger.info(
            "tool=%s city=%s metric=%s agg=%s samples=0",
            name,
            city,
            args.metric,
            args.aggregation,
        )
        return ToolResult(
            name=name,
            ok=False,
            error="no_data",
            detail="No hay observaciones para esa ciudad y ese rango.",
            count=0,
            filters=filters,
            latency_ms=elapsed,
        )

    value = round(float(result["value"]), 2)
    logger.info(
        "tool=%s city=%s metric=%s agg=%s samples=%s value=%s elapsed_ms=%s",
        name,
        city,
        args.metric,
        args.aggregation,
        samples,
        value,
        elapsed,
    )

    return ToolResult(
        name=name,
        ok=True,
        data={
            "value": value,
            "unit": METRIC_UNITS[args.metric],
            "metric": args.metric,
            "aggregation": args.aggregation,
            "samples": samples,
        },
        count=samples,
        filters=filters,
        latency_ms=elapsed,
    )


def comparar_ciudades(
    raw_args: dict[str, Any], *, tz: tzinfo = dt_timezone.utc
) -> ToolResult:
    started = time.monotonic()
    name = "comparar_ciudades"

    try:
        args = CompararCiudadesArgs.model_validate(raw_args or {})
    except PydanticValidationError as exc:
        return _validation_failure(name, exc.errors()[0].get("msg", "argumentos inválidos"))

    cities: list[str] = []
    seen: set[str] = set()
    for raw_city in args.cities:
        try:
            city = normalize_city(raw_city)
        except DjangoValidationError as exc:
            return _validation_failure(name, "; ".join(exc.messages))
        key = city.casefold()
        if key not in seen:
            seen.add(key)
            cities.append(city)

    if len(cities) < 2:
        return _validation_failure(name, "Se necesitan al menos 2 ciudades distintas para comparar.")

    aggregator = _AGGREGATIONS[args.aggregation]
    queryset = _apply_date_filters(
        WeatherData.objects.annotate(city_upper=Upper("city")).filter(
            city_upper__in=[city.upper() for city in cities]
        ),
        args.date_from,
        args.date_to,
        tz=tz,
    )
    rows = list(
        queryset.values("city").annotate(
            value=aggregator(args.metric),
            samples=Count("id"),
        )
    )

    elapsed = int((time.monotonic() - started) * 1000)
    filters = {
        "cities": cities,
        "metric": args.metric,
        "aggregation": args.aggregation,
        "date_from": args.date_from.isoformat() if args.date_from else None,
        "date_to": args.date_to.isoformat() if args.date_to else None,
    }

    if not rows:
        return ToolResult(
            name=name,
            ok=False,
            error="no_data",
            detail="No hay observaciones para las ciudades y el rango indicados.",
            count=0,
            filters=filters,
            latency_ms=elapsed,
        )

    ranking = sorted(
        (
            {
                "city": row["city"],
                "value": round(float(row["value"]), 2),
                "samples": int(row["samples"]),
            }
            for row in rows
            if row["value"] is not None
        ),
        key=lambda item: item["value"],
        reverse=True,
    )
    found_keys = {item["city"].casefold() for item in ranking}
    missing = [city for city in cities if city.casefold() not in found_keys]
    total_samples = sum(item["samples"] for item in ranking)

    return ToolResult(
        name=name,
        ok=True,
        data={
            "metric": args.metric,
            "aggregation": args.aggregation,
            "unit": METRIC_UNITS[args.metric],
            "ranking": ranking,
            "missing_cities": missing,
        },
        count=total_samples,
        filters=filters,
        latency_ms=elapsed,
    )


def _serialize_slot(slot: openweather.ForecastSlot) -> dict[str, Any]:
    return {
        "at": slot.at.isoformat(),
        "date": slot.at.date().isoformat(),
        "temperature": float(slot.temperature),
        "humidity": slot.humidity,
        "wind_speed": float(slot.wind_speed),
        "rain_probability": slot.rain_probability,
        "description": slot.description,
    }


def _summarize_forecast(slots: list[dict[str, Any]], days: int) -> dict[str, Any]:
    by_day: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for slot in slots:
        by_day[slot["date"]].append(slot)

    daily: list[dict[str, Any]] = []
    for day_key in sorted(by_day)[:days]:
        day_slots = by_day[day_key]
        descriptions = [s["description"] for s in day_slots if s["description"]]
        top_condition = Counter(descriptions).most_common(1)[0][0] if descriptions else ""
        daily.append(
            {
                "date": day_key,
                "temp_min": round(min(s["temperature"] for s in day_slots), 1),
                "temp_max": round(max(s["temperature"] for s in day_slots), 1),
                "humidity_avg": round(
                    sum(s["humidity"] for s in day_slots) / len(day_slots)
                ),
                "wind_max": round(max(s["wind_speed"] for s in day_slots), 1),
                "rain_probability_max": max(s["rain_probability"] for s in day_slots),
                "condition": top_condition,
            }
        )

    return {
        "units": {"temperature": "°C", "humidity": "%", "wind_speed": "m/s", "rain_probability": "%"},
        "next_hours": slots[:4],
        "daily": daily,
    }


def consultar_pronostico(
    raw_args: dict[str, Any], *, tz: tzinfo = dt_timezone.utc
) -> ToolResult:
    started = time.monotonic()
    name = "consultar_pronostico"

    try:
        args = ConsultarPronosticoArgs.model_validate(raw_args or {})
    except PydanticValidationError as exc:
        return _validation_failure(name, exc.errors()[0].get("msg", "argumentos inválidos"))

    if not args.city:
        return ToolResult(
            name=name,
            ok=False,
            error="missing_city",
            detail="Falta la ciudad para consultar el pronóstico.",
            requires_clarification=True,
            filters={"city": None, "days": args.days},
            latency_ms=int((time.monotonic() - started) * 1000),
        )

    try:
        city = normalize_city(args.city)
    except DjangoValidationError as exc:
        return _validation_failure(name, "; ".join(exc.messages))

    filters = {"city": city, "days": args.days}
    cache_key = f"{_FORECAST_CACHE_PREFIX}:{city.casefold()}"
    cached_slots = cache.get(cache_key)

    if cached_slots is None:
        if not openweather.is_configured():
            return ToolResult(
                name=name,
                ok=False,
                error="provider_not_configured",
                detail="OPENWEATHER_API_KEY no está configurada para pronósticos futuros.",
                filters=filters,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        try:
            raw_slots = openweather.fetch_forecast(city)
        except openweather.CityNotFound:
            return ToolResult(
                name=name,
                ok=False,
                error="no_data",
                detail=f"No se encontró pronóstico para {city}.",
                filters=filters,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        except openweather.OpenWeatherError as exc:
            return ToolResult(
                name=name,
                ok=False,
                error="provider_unavailable",
                detail=str(exc),
                filters=filters,
                latency_ms=int((time.monotonic() - started) * 1000),
            )

        cached_slots = [_serialize_slot(slot) for slot in raw_slots]
        cache.set(cache_key, cached_slots, settings.WEATHER_FORECAST_CACHE_TTL_SECONDS)

    summary = _summarize_forecast(cached_slots, args.days)
    elapsed = int((time.monotonic() - started) * 1000)

    return ToolResult(
        name=name,
        ok=True,
        data=summary,
        count=len(summary["daily"]),
        filters=filters,
        latency_ms=elapsed,
    )


def _tool_definition(name: str, description: str, model: type[BaseModel]) -> dict[str, Any]:
    raw_schema = model.model_json_schema()
    properties: dict[str, Any] = {}
    for prop_name, prop in raw_schema.get("properties", {}).items():
        cleaned = dict(prop)
        if "anyOf" in cleaned:
            non_null = [branch for branch in cleaned.pop("anyOf") if branch.get("type") != "null"]
            if non_null:
                cleaned.update(non_null[0])
        cleaned.pop("title", None)
        cleaned.pop("default", None)
        cleaned.pop("format", None)
        properties[prop_name] = cleaned

    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": raw_schema.get("required", []),
                "additionalProperties": False,
            },
        },
    }


TOOL_HANDLERS: dict[str, Callable[..., ToolResult]] = {
    "consultar_clima": consultar_clima,
    "calcular_estadistica": calcular_estadistica,
    "comparar_ciudades": comparar_ciudades,
    "consultar_pronostico": consultar_pronostico,
}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    _tool_definition(
        "consultar_clima",
        (
            "Devuelve observaciones climáticas reales guardadas en la base para "
            "una ciudad, opcionalmente acotadas por rango de fechas. Úsala para "
            "datos puntuales o listados recientes."
        ),
        ConsultarClimaArgs,
    ),
    _tool_definition(
        "calcular_estadistica",
        (
            "Calcula promedio, mínimo o máximo de una métrica para una ciudad y un "
            "rango de fechas directamente en la base de datos."
        ),
        CalcularEstadisticaArgs,
    ),
    _tool_definition(
        "comparar_ciudades",
        (
            "Compara de 2 a 6 ciudades en una sola consulta calculando promedio, "
            "mínimo o máximo de una métrica y devolviendo el ranking ordenado."
        ),
        CompararCiudadesArgs,
    ),
    _tool_definition(
        "consultar_pronostico",
        (
            "Consulta el pronóstico meteorológico de 1 a 5 días para una ciudad "
            "(temperatura, humedad, viento, probabilidad de lluvia y condición). "
            "Úsala para preguntas sobre hoy, mañana o recomendaciones de actividades."
        ),
        ConsultarPronosticoArgs,
    ),
]


def execute_tool(
    name: str, arguments: dict[str, Any], *, tz: tzinfo = dt_timezone.utc
) -> ToolResult:
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        logger.warning("unknown tool requested name=%s", name)
        return ToolResult(
            name=name,
            ok=False,
            error="unknown_tool",
            detail=f"La tool {name!r} no existe.",
        )

    try:
        return handler(arguments, tz=tz)
    except Exception:
        logger.exception("tool crashed name=%s", name)
        return ToolResult(
            name=name,
            ok=False,
            error="tool_exception",
            detail="La tool falló de forma inesperada.",
        )
