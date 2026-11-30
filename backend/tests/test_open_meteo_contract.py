"""Probes T4 (Contract, S4, S5/L5) del spec odd/tasks/open-meteo-redesign.md."""
import importlib
from datetime import timedelta
from decimal import Decimal

from django.db import migrations
from django.utils import timezone

from weather.models import WeatherData

DASHBOARD_URL = "/api/dashboard-data/"
TOP = {"generated_at", "window_hours", "bucket_seconds", "refresh_interval_seconds",
       "degraded", "cities", "series"}
CITY = {"city", "status", "current", "stats", "coordinates", "forecast"}
OBS = {"city", "temperature", "humidity", "wind_speed", "feels_like", "pressure",
       "condition", "timestamp", "age_seconds", "source"}
FCAST = {"timestamp", "temperature", "humidity", "wind_speed",
         "precipitation_probability", "condition"}
SERIES = {"timestamp", "city", "temperature", "humidity", "wind_speed", "estimated"}


def test_dashboard_payload_exposes_exactly_the_contract_keys(
    client, two_cities_with_details, monkeypatch
):
    """Contract: key sets and types of dashboard-data (no provider_configured)."""
    from weather.services import open_meteo

    def fake_forecast(city: str, *, now=None):
        base = timezone.now()
        return [
            open_meteo.ForecastSlot(
                at=base + timedelta(hours=3 * step),
                local_date=(base + timedelta(hours=3 * step)).date(),
                temperature=Decimal("20.00"),
                humidity=55,
                wind_speed=Decimal("3.00"),
                precipitation_probability=10,
                condition="Despejado",
            )
            for step in range(1, 3)
        ]

    monkeypatch.setattr(open_meteo, "fetch_forecast", fake_forecast)

    payload = client.get(DASHBOARD_URL, {"cities": "Madrid,Lima"}).json()

    assert set(payload) == TOP
    assert "provider_configured" not in payload
    for item in payload["cities"]:
        assert set(item) == CITY
        assert item["status"] in {"ok", "no_data"}
        assert set(item["current"]) == OBS
        assert item["current"]["source"] in {"live", "cache", "db_fallback"}
        if item["coordinates"] is not None:
            assert set(item["coordinates"]) == {"lat", "lon"}
        for slot in item["forecast"]:
            assert set(slot) == FCAST
            assert isinstance(slot["precipitation_probability"], int)
    for point in payload["series"]:
        assert set(point) == SERIES


def test_estimated_recent_hours_never_reach_the_database(client, db, monkeypatch):
    """S4/risk-1: the completed points are Redis-only; their hours are never rows."""
    from weather.services import open_meteo

    now = timezone.now()
    WeatherData.objects.create(city="Ushuaia", temperature=Decimal("5.00"),
                               humidity=80, wind_speed=Decimal("4.00"), timestamp=now)
    stamps = [
        (now - timedelta(hours=step)).replace(minute=0, second=0, microsecond=0)
        for step in range(1, 4)
    ]

    def fake_recent(city: str, *, hours: int, now=None):
        return [
            open_meteo.HourlyPoint(at=stamp, temperature=Decimal("5.50"),
                                   humidity=78, wind_speed=Decimal("4.50"))
            for stamp in stamps
        ]

    monkeypatch.setattr(open_meteo, "fetch_recent_hours", fake_recent)

    payload = client.get(DASHBOARD_URL, {"cities": "Ushuaia"}).json()

    assert len([p for p in payload["series"] if p["estimated"]]) == 3
    stored = set(WeatherData.objects.filter(city="Ushuaia").values_list("timestamp", flat=True))
    assert all(stamp not in stored for stamp in stamps)
    assert WeatherData.objects.filter(city="Ushuaia").count() == 1


def test_details_migration_is_offline_and_nullable():
    """S5/L5: schema migration only adds nullable columns, never calls the network."""
    module = importlib.import_module("weather.migrations.0005_weatherdata_details")

    assert module.Migration.dependencies == [("weather", "0004_trackedcity_coordinates")]
    for operation in module.Migration.operations:
        assert isinstance(operation, migrations.AddField)
        assert operation.field.null is True
