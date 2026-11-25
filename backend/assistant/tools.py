"""Typed tools over the persisted weather history.

The brief's constraints are enforced here, structurally rather than by asking the
model nicely:

* **No arbitrary SQL.** Every query is built by the Django ORM, which emits
  bound parameters. There is no string concatenation and no raw cursor in this
  module.
* **No shell, no free URLs.** Nothing here can execute a process or reach the
  network.
* **Arguments are validated.** Pydantic models with `extra="forbid"` reject any
  field the schema does not declare, so an injected argument cannot ride along.
* **Arithmetic happens in Postgres.** `calcular_estadistica` calls Avg/Min/Max;
  the model never computes a number, it only reads one.
* **Evidence is part of the result.** Every result carries the filters that were
  applied and how many rows backed it, which is what lets the agent cite its
  sources instead of asserting.

Two failure shapes are returned as data, not exceptions, because the agent has to
react to them:

* `requires_clarification=True` -- an essential argument is missing (the user
  asked "how hot was it?" without a city). The model must ask, not guess.
* `ok=False` with an `error` code -- the call was invalid or returned nothing.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Literal

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Avg, Count, Max, Min, QuerySet
from pydantic import BaseModel, ConfigDict, Field, ValidationError as PydanticValidationError

from weather.models import WeatherData
from weather.validation import (
    iso_z,
    normalize_city,
    to_aware_end,
    to_aware_start,
)

logger = logging.getLogger("assistant.tools")

METRIC_FIELDS: dict[str, str] = {
    "temperature": "temperature",
    "humidity": "humidity",
    "wind_speed": "wind_speed",
}

METRIC_UNITS: dict[str, str] = {
    "temperature": "°C",
    "humidity": "%",
    "wind_speed": "m/s",
}


# ---------------------------------------------------------------------------
# Argument schemas
# ---------------------------------------------------------------------------
class ConsultarClimaArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str | None = Field(
        default=None,
        description="Nombre de la ciudad. Si falta, la tool lo reporta y el "
        "asistente debe pedirlo en vez de adivinar.",
    )
    date_from: date | None = Field(
        default=None, description="Fecha inicial inclusive, formato AAAA-MM-DD."
    )
    date_to: date | None = Field(
        default=None, description="Fecha final inclusive, formato AAAA-MM-DD."
    )
    limit: int = Field(
        default=10, ge=1, le=50, description="Cantidad máxima de filas a devolver."
    )


class CalcularEstadisticaArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str = Field(description="Nombre de la ciudad sobre la que calcular.")
    metric: Literal["temperature", "humidity", "wind_speed"] = Field(
        description="Métrica a agregar."
    )
    aggregation: Literal["avg", "min", "max"] = Field(
        description="Operación de agregación."
    )
    date_from: date | None = Field(default=None, description="Desde, AAAA-MM-DD.")
    date_to: date | None = Field(default=None, description="Hasta, AAAA-MM-DD.")


# ---------------------------------------------------------------------------
# Result envelope
# ---------------------------------------------------------------------------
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
        """JSON handed back to the model, bounded so a huge result cannot flood
        the context window (and the bill)."""
        payload = {
            "ok": self.ok,
            "tool": self.name,
            "filters": self.filters,
            "row_count": self.count,
            "data": self.data,
        }
        if self.error:
            payload["error"] = self.error
        if self.requires_clarification:
            payload["requires_clarification"] = True
        text = json.dumps(payload, ensure_ascii=False, default=str)
        limit = settings.AGENT_TOOL_PAYLOAD_MAX_CHARS
        if len(text) > limit:
            text = text[: limit - 60] + '", "truncated": true}'
        return text

    def to_summary(self) -> dict[str, Any]:
        """Compact, sanitised record persisted for the run audit."""
        summary: dict[str, Any] = {"filters": self.filters, "row_count": self.count}
        if self.error:
            summary["error"] = self.error
        if self.requires_clarification:
            summary["requires_clarification"] = True
        if "value" in self.data:
            summary["value"] = self.data["value"]
            # The unit travels with the number. Without it the UI can only render
            # a bare 21.4, and a temperature without °C is a different kind of
            # wrong from a temperature that is missing.
            if "unit" in self.data:
                summary["unit"] = self.data["unit"]
        if self.data.get("rows"):
            # A handful of rows is enough for a human to confirm grounding; the
            # full set stays in the conversation stream only.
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
        requires_clarification=False,
    )


def _apply_date_filters(
    queryset: QuerySet[WeatherData], date_from: date | None, date_to: date | None
) -> QuerySet[WeatherData]:
    if date_from:
        queryset = queryset.filter(timestamp__gte=to_aware_start(date_from))
    if date_to:
        queryset = queryset.filter(timestamp__lte=to_aware_end(date_to))
    return queryset


def _filters_dict(
    city: str | None, date_from: date | None, date_to: date | None
) -> dict[str, Any]:
    return {
        "city": city,
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
    }


# ---------------------------------------------------------------------------
# consultar_clima
# ---------------------------------------------------------------------------
def consultar_clima(raw_args: dict[str, Any]) -> ToolResult:
    """Return real rows from the persisted history for a city and date range."""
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
        WeatherData.objects.filter(city__iexact=city), args.date_from, args.date_to
    )
    total = queryset.count()

    rows = [
        _row_payload(row)
        for row in queryset.order_by("-timestamp").values(
            "id", "city", "temperature", "humidity", "wind_speed", "timestamp"
        )[: args.limit]
    ]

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


# ---------------------------------------------------------------------------
# calcular_estadistica
# ---------------------------------------------------------------------------
_AGGREGATIONS: dict[str, Callable[[str], Any]] = {
    "avg": Avg,
    "min": Min,
    "max": Max,
}


def calcular_estadistica(raw_args: dict[str, Any]) -> ToolResult:
    """Average / min / max of one metric, computed by the database."""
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

    field_name = METRIC_FIELDS[args.metric]
    aggregator = _AGGREGATIONS[args.aggregation]

    queryset = _apply_date_filters(
        WeatherData.objects.filter(city__iexact=city), args.date_from, args.date_to
    )
    result = queryset.aggregate(value=aggregator(field_name), samples=Count("id"))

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


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
TOOL_HANDLERS: dict[str, Callable[[dict[str, Any]], ToolResult]] = {
    "consultar_clima": consultar_clima,
    "calcular_estadistica": calcular_estadistica,
}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "consultar_clima",
            "description": (
                "Devuelve observaciones climáticas reales guardadas en la base para "
                "una ciudad, opcionalmente acotadas por rango de fechas. Usala cuando "
                "el usuario pida datos, listados o valores concretos. Si falta la "
                "ciudad, la tool lo indica y hay que pedirla."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "Nombre de la ciudad, por ejemplo 'Madrid'.",
                    },
                    "date_from": {
                        "type": "string",
                        "description": "Fecha inicial inclusive en formato AAAA-MM-DD.",
                    },
                    "date_to": {
                        "type": "string",
                        "description": "Fecha final inclusive en formato AAAA-MM-DD.",
                    },
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 50,
                        "description": "Máximo de filas a devolver (por defecto 10).",
                    },
                },
                "required": [],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calcular_estadistica",
            "description": (
                "Calcula promedio, mínimo o máximo de una métrica para una ciudad y un "
                "rango de fechas. La aritmética se hace en la base de datos, no en el "
                "modelo: usala siempre que el usuario pida un número agregado."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {
                        "type": "string",
                        "description": "Nombre de la ciudad.",
                    },
                    "metric": {
                        "type": "string",
                        "enum": ["temperature", "humidity", "wind_speed"],
                        "description": "Métrica a agregar.",
                    },
                    "aggregation": {
                        "type": "string",
                        "enum": ["avg", "min", "max"],
                        "description": "Operación de agregación.",
                    },
                    "date_from": {
                        "type": "string",
                        "description": "Fecha inicial inclusive en formato AAAA-MM-DD.",
                    },
                    "date_to": {
                        "type": "string",
                        "description": "Fecha final inclusive en formato AAAA-MM-DD.",
                    },
                },
                "required": ["city", "metric", "aggregation"],
                "additionalProperties": False,
            },
        },
    },
]


def execute_tool(name: str, arguments: dict[str, Any]) -> ToolResult:
    """Dispatch one tool call. Unknown tools are data, not exceptions."""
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
        return handler(arguments)
    except Exception:
        # A tool bug must not take down the conversation; it becomes a visible,
        # sanitised error the model can report.
        logger.exception("tool crashed name=%s", name)
        return ToolResult(
            name=name,
            ok=False,
            error="tool_exception",
            detail="La tool falló de forma inesperada.",
        )
