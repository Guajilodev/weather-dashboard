"""Tests for `backfill_weather_details` (S5) and the new fields in `seed_weather`.

The provider is always mocked: these tests never open a socket.
"""

from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone

from weather.models import WeatherData
from weather.services import open_meteo

pytestmark = pytest.mark.django_db

BASE = datetime(2026, 1, 15, 10, 0, tzinfo=dt_timezone.utc)


def _row(city: str, moment: datetime, **overrides) -> WeatherData:
    fields = {
        "city": city,
        "temperature": Decimal("20.00"),
        "humidity": 50,
        "wind_speed": Decimal("2.00"),
        "timestamp": moment,
    }
    fields.update(overrides)
    return WeatherData.objects.create(**fields)


def _details():
    return [
        open_meteo.HourlyDetail(
            at=BASE,
            feels_like=Decimal("19.00"),
            pressure=Decimal("1012.00"),
            condition="Despejado",
        ),
        open_meteo.HourlyDetail(
            at=BASE + timedelta(hours=1),
            feels_like=Decimal("18.50"),
            pressure=Decimal("1011.00"),
            condition="Parcialmente nublado",
        ),
        open_meteo.HourlyDetail(
            at=BASE + timedelta(hours=2),
            feels_like=Decimal("18.00"),
            pressure=Decimal("1010.00"),
            condition="Lluvia ligera",
        ),
    ]


def test_backfill_matches_every_row_to_the_nearest_hour(monkeypatch):
    near_before = _row("Madrid", BASE + timedelta(minutes=20))  # -> 10:00
    near_after = _row("Madrid", BASE + timedelta(minutes=40))  # -> 11:00
    too_far = _row("Madrid", BASE + timedelta(hours=5))  # sin hora cercana
    calls: list[dict] = []

    def fake_details(city, *, since, now=None):
        calls.append({"city": city, "since": since})
        return _details()

    monkeypatch.setattr(open_meteo, "fetch_hourly_details", fake_details)
    out = StringIO()

    call_command("backfill_weather_details", "--cities", "Madrid", stdout=out)

    first = WeatherData.objects.get(pk=near_before.pk)
    second = WeatherData.objects.get(pk=near_after.pk)
    far = WeatherData.objects.get(pk=too_far.pk)

    assert first.feels_like == Decimal("19.00")
    assert first.pressure == Decimal("1012.00")
    assert first.condition == "Despejado"
    assert second.feels_like == Decimal("18.50")
    assert second.condition == "Parcialmente nublado"
    assert (far.feels_like, far.pressure, far.condition) == (None, None, None)

    assert WeatherData.objects.count() == 3
    assert [r.timestamp for r in WeatherData.objects.order_by("timestamp")] == [
        near_before.timestamp,
        near_after.timestamp,
        too_far.timestamp,
    ]
    assert len(calls) == 1
    assert calls[0]["city"] == "Madrid"
    assert calls[0]["since"] <= min(r.timestamp for r in (near_before, near_after, too_far))


def test_backfill_is_idempotent_and_skips_complete_cities(monkeypatch):
    _row("Madrid", BASE + timedelta(minutes=20))

    monkeypatch.setattr(open_meteo, "fetch_hourly_details", lambda city, *, since, now=None: _details())
    call_command("backfill_weather_details", "--cities", "Madrid", stdout=StringIO())
    filled = WeatherData.objects.get()
    filled.temperature = Decimal("11.11")  # marca que la fila no se toca
    filled.save()

    def forbidden(city, *, since, now=None):
        raise AssertionError("no debe consultarse al proveedor si las filas ya están completas")

    monkeypatch.setattr(open_meteo, "fetch_hourly_details", forbidden)
    out = StringIO()
    call_command("backfill_weather_details", "--cities", "Madrid", stdout=out)

    row = WeatherData.objects.get()
    assert row.feels_like == Decimal("19.00")
    assert row.temperature == Decimal("11.11")
    assert "completas" in out.getvalue()


def test_backfill_overwrite_replaces_existing_values(monkeypatch):
    _row("Madrid", BASE + timedelta(minutes=20), feels_like=Decimal("1.00"),
         pressure=Decimal("2.00"), condition="Viejo")

    monkeypatch.setattr(open_meteo, "fetch_hourly_details", lambda city, *, since, now=None: _details())
    call_command("backfill_weather_details", "--cities", "Madrid", "--overwrite", stdout=StringIO())

    row = WeatherData.objects.get()
    assert row.feels_like == Decimal("19.00")
    assert row.pressure == Decimal("1012.00")
    assert row.condition == "Despejado"


def test_backfill_leaves_fields_the_provider_could_not_fill(monkeypatch):
    row = _row("Madrid", BASE + timedelta(minutes=5))
    details = [
        open_meteo.HourlyDetail(at=BASE, feels_like=None, pressure=Decimal("1013.00"), condition=None)
    ]

    monkeypatch.setattr(open_meteo, "fetch_hourly_details", lambda city, *, since, now=None: details)
    call_command("backfill_weather_details", "--cities", "Madrid", stdout=StringIO())

    fresh = WeatherData.objects.get(pk=row.pk)
    assert fresh.feels_like is None
    assert fresh.pressure == Decimal("1013.00")
    assert fresh.condition is None


@pytest.mark.parametrize(
    "failure",
    [
        open_meteo.ProviderUnavailable("provider down"),
        open_meteo.CityNotFound("no existe"),
        open_meteo.InvalidProviderPayload("basura"),
    ],
)
def test_backfill_survives_provider_failures(monkeypatch, failure):
    row = _row("Madrid", BASE)
    _row("Lima", BASE)

    def failing(city, *, since, now=None):
        raise failure

    monkeypatch.setattr(open_meteo, "fetch_hourly_details", failing)
    out = StringIO()

    call_command("backfill_weather_details", stdout=out)

    for fresh in WeatherData.objects.all():
        assert (fresh.feels_like, fresh.pressure, fresh.condition) == (None, None, None)
    assert WeatherData.objects.count() == 2
    assert "Madrid" in out.getvalue()


def test_backfill_groups_calls_per_city_and_defaults_to_all_rows(monkeypatch):
    _row("Madrid", BASE)
    _row("Lima", BASE + timedelta(hours=1))
    seen: list[str] = []

    def fake_details(city, *, since, now=None):
        seen.append(city)
        return _details()

    monkeypatch.setattr(open_meteo, "fetch_hourly_details", fake_details)

    call_command("backfill_weather_details", stdout=StringIO())

    assert sorted(seen) == ["Lima", "Madrid"]


def test_backfill_reports_when_there_is_nothing_to_do():
    out = StringIO()

    call_command("backfill_weather_details", stdout=out)

    assert "No hay filas" in out.getvalue()


# ------------------------------------------------------------------ seed

def test_seed_fills_the_new_fields(settings):
    settings.WEATHER_SERIES_HOURS = 2

    call_command("seed_weather", "--cities", "Valencia", stdout=StringIO())

    rows = list(WeatherData.objects.filter(city="Valencia"))
    assert len(rows) == 24
    for row in rows:
        assert row.feels_like is not None
        assert Decimal("870") <= row.pressure <= Decimal("1100")
        assert row.condition


def test_seed_uses_the_open_meteo_label_vocabulary(settings):
    settings.WEATHER_SERIES_HOURS = 24

    call_command("seed_weather", "--cities", "Sevilla", stdout=StringIO())

    labels = set(WeatherData.objects.filter(city="Sevilla").values_list("condition", flat=True))
    assert labels
    assert labels <= set(open_meteo.WEATHER_CODE_LABELS.values())
