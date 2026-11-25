"""Agent tool tests.

These pin the guarantees the brief asks for: real rows only, arithmetic in the
backend, validated arguments, and an explicit refusal path instead of invention.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from assistant.tools import execute_tool
from weather.models import WeatherData


@pytest.fixture
def history(db) -> None:
    now = timezone.now()
    WeatherData.objects.bulk_create(
        [
            WeatherData(
                city="Madrid",
                temperature=Decimal("10.00"),
                humidity=40,
                wind_speed=Decimal("2.00"),
                timestamp=now - timedelta(hours=3),
            ),
            WeatherData(
                city="Madrid",
                temperature=Decimal("20.00"),
                humidity=60,
                wind_speed=Decimal("4.00"),
                timestamp=now - timedelta(hours=2),
            ),
            WeatherData(
                city="Madrid",
                temperature=Decimal("30.00"),
                humidity=80,
                wind_speed=Decimal("6.00"),
                timestamp=now - timedelta(hours=1),
            ),
        ]
    )


def test_consultar_clima_returns_real_rows(history):
    result = execute_tool("consultar_clima", {"city": "Madrid", "limit": 2})

    assert result.ok is True
    assert result.count == 3
    assert result.data["returned"] == 2
    assert result.data["total_matching"] == 3
    assert result.data["rows"][0]["temperature"] == 30.0
    assert result.filters["city"] == "Madrid"


def test_consultar_clima_without_city_asks_for_clarification(history):
    result = execute_tool("consultar_clima", {})

    assert result.ok is False
    assert result.error == "missing_city"
    assert result.requires_clarification is True
    assert result.count == 0
    assert result.data == {}


def test_consultar_clima_rejects_undeclared_arguments(history):
    result = execute_tool("consultar_clima", {"city": "Madrid", "sql": "DROP TABLE x"})

    assert result.ok is False
    assert result.error == "invalid_arguments"


def test_consultar_clima_rejects_cities_with_disallowed_characters(history):
    result = execute_tool("consultar_clima", {"city": "'; DROP TABLE weather_weatherdata; --"})

    assert result.ok is False
    assert result.error == "invalid_arguments"


def test_consultar_clima_filters_by_date_range(history):
    today = timezone.now().date()

    result = execute_tool(
        "consultar_clima",
        {"city": "Madrid", "date_from": today.isoformat(), "date_to": today.isoformat()},
    )

    assert result.ok is True
    assert result.count == 3
    assert result.filters["date_from"] == today.isoformat()


def test_consultar_clima_for_unknown_city_reports_zero_rows(history):
    result = execute_tool("consultar_clima", {"city": "Atlantis"})

    assert result.ok is True
    assert result.count == 0
    assert result.data["rows"] == []


def test_consultar_clima_content_is_bounded(history):
    result = execute_tool("consultar_clima", {"city": "Madrid"})

    assert len(result.to_model_payload()) <= 2000


def test_calcular_estadistica_averages_in_the_database(history):
    result = execute_tool(
        "calcular_estadistica",
        {"city": "Madrid", "metric": "temperature", "aggregation": "avg"},
    )

    assert result.ok is True
    assert result.data["value"] == 20.0
    assert result.data["unit"] == "°C"
    assert result.data["samples"] == 3
    assert result.count == 3


def test_calcular_estadistica_min_and_max(history):
    low = execute_tool(
        "calcular_estadistica",
        {"city": "Madrid", "metric": "temperature", "aggregation": "min"},
    )
    high = execute_tool(
        "calcular_estadistica",
        {"city": "Madrid", "metric": "temperature", "aggregation": "max"},
    )

    assert (low.data["value"], high.data["value"]) == (10.0, 30.0)


def test_calcular_estadistica_with_no_data_refuses(history):
    result = execute_tool(
        "calcular_estadistica",
        {"city": "Atlantis", "metric": "temperature", "aggregation": "avg"},
    )

    assert result.ok is False
    assert result.error == "no_data"
    assert result.count == 0
    assert "value" not in result.data


def test_calcular_estadistica_rejects_unknown_metric(history):
    result = execute_tool(
        "calcular_estadistica",
        {"city": "Madrid", "metric": "pressure", "aggregation": "avg"},
    )

    assert result.ok is False
    assert result.error == "invalid_arguments"


def test_unknown_tool_is_reported_not_raised(history):
    result = execute_tool("drop_database", {})

    assert result.ok is False
    assert result.error == "unknown_tool"


def test_tool_summary_is_sanitised_and_small(history):
    result = execute_tool("consultar_clima", {"city": "Madrid"})

    summary = result.to_summary()

    assert summary["row_count"] == 3
    assert set(summary) <= {
        "filters",
        "row_count",
        "error",
        "requires_clarification",
        "value",
        "unit",
        "sample_rows",
    }
    assert len(summary["sample_rows"]) == 3
