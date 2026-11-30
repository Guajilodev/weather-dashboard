from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from assistant.tools import execute_tool
from weather.models import WeatherData


@pytest.fixture
def history(db) -> None:
    now = timezone.now().replace(hour=12, minute=0, second=0, microsecond=0)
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


def test_inverted_date_range_is_rejected_by_tools(history):
    result = execute_tool(
        "consultar_clima",
        {"city": "Madrid", "date_from": "2026-05-10", "date_to": "2026-05-01"},
    )

    assert result.ok is False
    assert result.error == "invalid_arguments"
    assert "date_from" in result.to_model_payload()


def test_truncated_model_payload_remains_valid_json(history, settings):
    import json

    settings.AGENT_TOOL_PAYLOAD_MAX_CHARS = 260
    result = execute_tool("consultar_clima", {"city": "Madrid", "limit": 10})

    raw = result.to_model_payload()
    assert len(raw) <= 260
    parsed = json.loads(raw)
    assert parsed["truncated"] is True


def test_tool_definitions_match_pydantic_schemas():
    from assistant.tools import TOOL_DEFINITIONS

    by_name = {item["function"]["name"]: item["function"]["parameters"] for item in TOOL_DEFINITIONS}
    assert set(by_name) == {
        "consultar_clima",
        "calcular_estadistica",
        "comparar_ciudades",
        "consultar_pronostico",
    }
    assert set(by_name["calcular_estadistica"]["required"]) == {"city", "metric", "aggregation"}
    assert by_name["consultar_clima"]["additionalProperties"] is False
    assert by_name["calcular_estadistica"]["properties"]["metric"]["enum"] == [
        "temperature",
        "humidity",
        "wind_speed",
    ]


def test_comparar_ciudades_ranks_in_database(two_cities):
    result = execute_tool(
        "comparar_ciudades",
        {"cities": ["madrid", "Lima", "Atlantis"], "metric": "temperature", "aggregation": "avg"},
    )

    assert result.ok is True
    assert [row["city"] for row in result.data["ranking"]] == ["Lima", "Madrid"]
    assert result.data["ranking"][0]["value"] == 25.0
    assert result.data["missing_cities"] == ["Atlantis"]


def test_consultar_pronostico_summarizes_and_caches(db, settings, monkeypatch):
    from weather.services import openweather

    settings.OPENWEATHER_API_KEY = "fake-key"
    now = timezone.now()
    calls: list[str] = []

    def fake_forecast(city: str) -> list[openweather.ForecastSlot]:
        calls.append(city)
        return [
            openweather.ForecastSlot(
                at=now + timedelta(hours=3),
                temperature=Decimal("22.00"),
                humidity=50,
                wind_speed=Decimal("3.50"),
                rain_probability=20,
                description="cielo claro",
            ),
            openweather.ForecastSlot(
                at=now + timedelta(hours=6),
                temperature=Decimal("25.00"),
                humidity=40,
                wind_speed=Decimal("4.20"),
                rain_probability=60,
                description="lluvia ligera",
            ),
        ]

    monkeypatch.setattr(openweather, "fetch_forecast", fake_forecast)

    first = execute_tool("consultar_pronostico", {"city": "Madrid", "days": 2})
    second = execute_tool("consultar_pronostico", {"city": "madrid", "days": 2})

    assert first.ok is True
    assert second.ok is True
    assert len(calls) == 1
    assert first.data["daily"][0]["rain_probability_max"] == 60
    assert len(first.data["next_hours"]) == 2


def test_consultar_pronostico_reports_unconfigured_without_api_key(db, settings):
    settings.OPENWEATHER_API_KEY = ""

    result = execute_tool("consultar_pronostico", {"city": "Madrid"})

    assert result.ok is False
    assert result.error == "provider_not_configured"


def test_agent_marks_tool_error_and_keeps_single_system_message(db, settings, monkeypatch):
    from types import SimpleNamespace

    from assistant import agent
    from assistant.models import AgentRun, Conversation, Message

    settings.LLM_API_KEY = "fake-key"
    conversation = Conversation.objects.create(title="test")
    Message.objects.create(conversation=conversation, role=Message.Role.USER, content="clima")

    seen_calls: list[dict] = []
    responses = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="",
                        tool_calls=[
                            SimpleNamespace(
                                id="call_1",
                                function=SimpleNamespace(
                                    name="consultar_clima",
                                    arguments='{"city": "Madrid", "sql": "bad"}',
                                ),
                            )
                        ],
                    )
                )
            ]
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="No pude consultar por un error de parámetros.",
                        tool_calls=[],
                    )
                )
            ]
        ),
    ]

    def fake_completion(messages, *, tools=None):
        seen_calls.append({"messages": messages, "tools": tools})
        return responses.pop(0)

    monkeypatch.setattr(agent, "_completion", fake_completion)

    outcome = agent.run_agent(conversation, selected_cities=["Madrid"])

    assert outcome.status == AgentRun.Status.TOOL_ERROR
    assert seen_calls[1]["tools"] is not None
    assert sum(1 for msg in seen_calls[1]["messages"] if msg["role"] == "system") == 1
    assert timezone.now().date().isoformat() in seen_calls[0]["messages"][0]["content"]
    assert "Madrid" in seen_calls[0]["messages"][0]["content"]


def test_date_filter_respects_user_timezone(db):
    from datetime import datetime, timezone as dt_timezone
    from zoneinfo import ZoneInfo

    WeatherData.objects.create(
        city="Bogotá",
        temperature=Decimal("16.00"),
        humidity=70,
        wind_speed=Decimal("2.00"),
        timestamp=datetime(2026, 11, 30, 1, 0, tzinfo=dt_timezone.utc),
    )

    utc_result = execute_tool(
        "consultar_clima",
        {"city": "Bogotá", "date_from": "2026-11-29", "date_to": "2026-11-29"},
    )
    local_result = execute_tool(
        "consultar_clima",
        {"city": "Bogotá", "date_from": "2026-11-29", "date_to": "2026-11-29"},
        tz=ZoneInfo("America/Bogota"),
    )

    assert utc_result.count == 0
    assert local_result.count == 1


def test_parse_forecast_groups_slots_by_city_timezone():
    from datetime import datetime, timezone as dt_timezone

    from weather.services.openweather import _parse_forecast

    ts = int(datetime(2026, 11, 30, 1, 0, tzinfo=dt_timezone.utc).timestamp())
    slots = _parse_forecast(
        {
            "city": {"timezone": -18000},
            "list": [
                {
                    "dt": ts,
                    "main": {"temp": 18.0, "humidity": 65},
                    "wind": {"speed": 2.0},
                    "pop": 0.4,
                    "weather": [{"description": "nubes"}],
                }
            ],
        }
    )

    assert slots[0].at.date().isoformat() == "2026-11-29"
    assert slots[0].at.hour == 20


def test_consultar_clima_falls_back_to_live_openweather_when_city_not_in_db(
    db, settings, monkeypatch
):
    from weather.services import openweather

    settings.OPENWEATHER_API_KEY = "fake-key"
    monkeypatch.setattr(
        openweather,
        "fetch_current",
        lambda city: openweather.Observation(
            city=city,
            temperature=Decimal("24.50"),
            humidity=62,
            wind_speed=Decimal("3.10"),
            observed_at=timezone.now(),
        ),
    )

    live_result = execute_tool("consultar_clima", {"city": "Valencia"})
    past_result = execute_tool(
        "consultar_clima",
        {"city": "Valencia", "date_from": "1990-01-01", "date_to": "1990-01-31"},
    )

    assert live_result.ok is True
    assert live_result.count == 1
    assert live_result.data["source"] == "live_openweather"
    assert live_result.data["rows"][0]["temperature"] == 24.5
    assert past_result.count == 0
