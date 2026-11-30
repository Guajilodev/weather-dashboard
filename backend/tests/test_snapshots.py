from datetime import timedelta, timezone as dt_timezone
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.utils import timezone

from weather.models import TrackedCity, WeatherData
from weather.services import open_meteo, snapshots
from weather.services.realtime import snapshot_payload
from weather.validation import iso_z


def _observation(city: str = "Madrid") -> open_meteo.Observation:
    return open_meteo.Observation(
        city=city,
        temperature=Decimal("21.40"),
        humidity=55,
        wind_speed=Decimal("3.10"),
        observed_at=timezone.now(),
        feels_like=Decimal("24.10"),
        pressure=Decimal("1012.30"),
        condition="Lluvia ligera",
    )


def _slot(hours_ahead: int = 3, probability: int = 20) -> open_meteo.ForecastSlot:
    at = (timezone.now() + timedelta(hours=hours_ahead)).astimezone(dt_timezone.utc)
    return open_meteo.ForecastSlot(
        at=at,
        local_date=at.date(),
        temperature=Decimal("22.00"),
        humidity=50,
        wind_speed=Decimal("3.50"),
        precipitation_probability=probability,
        condition="Parcialmente nublado",
    )


def test_persist_dedupes_inside_the_window(db):
    first, first_created = snapshots.persist_observation(
        "Madrid", temperature=20, humidity=50, wind_speed=2
    )
    second, second_created = snapshots.persist_observation(
        "Madrid", temperature=25, humidity=60, wind_speed=3
    )

    assert first_created is True
    assert second_created is False
    assert second.pk == first.pk
    assert WeatherData.objects.count() == 1
    assert second.temperature == Decimal("20.00")


def test_persist_stores_the_detail_fields(db):
    row, created = snapshots.persist_observation(
        "Madrid",
        temperature=20,
        humidity=50,
        wind_speed=2,
        feels_like=Decimal("21.50"),
        pressure=Decimal("1013.25"),
        condition="Despejado",
    )

    assert created is True
    assert row.feels_like == Decimal("21.50")
    assert row.pressure == Decimal("1013.25")
    assert row.condition == "Despejado"


def test_persist_leaves_details_null_when_unknown(db):
    row, _ = snapshots.persist_observation(
        "Madrid", temperature=20, humidity=50, wind_speed=2
    )

    assert (row.feels_like, row.pressure, row.condition) == (None, None, None)


def test_snapshot_payload_exposes_the_observation_contract(db):
    row = WeatherData.objects.create(
        city="Madrid",
        temperature=Decimal("20.00"),
        humidity=50,
        wind_speed=Decimal("2.00"),
        timestamp=timezone.now(),
    )

    payload = snapshot_payload(row, "live")

    assert set(payload) == {
        "city",
        "temperature",
        "humidity",
        "wind_speed",
        "feels_like",
        "pressure",
        "condition",
        "timestamp",
        "age_seconds",
        "source",
    }
    assert payload["feels_like"] is None
    assert payload["pressure"] is None
    assert payload["condition"] == ""


def test_persist_does_not_store_the_same_observation_twice(db):
    observed_at = timezone.now() - timedelta(minutes=5)

    first, first_created = snapshots.persist_observation(
        "Madrid",
        temperature=20,
        humidity=50,
        wind_speed=2,
        observed_at=observed_at,
    )
    second, second_created = snapshots.persist_observation(
        "Madrid",
        temperature=21,
        humidity=51,
        wind_speed=3,
        observed_at=observed_at,
    )

    assert first_created is True
    assert second_created is False
    assert second.pk == first.pk
    assert WeatherData.objects.count() == 1
    assert second.temperature == Decimal("20.00")


def test_persist_stores_a_distinct_observation_outside_the_window(db):
    older = timezone.now() - timedelta(minutes=5)
    newer = older + timedelta(minutes=4)

    first, first_created = snapshots.persist_observation(
        "Madrid", temperature=20, humidity=50, wind_speed=2, observed_at=older
    )
    second, second_created = snapshots.persist_observation(
        "Madrid", temperature=22, humidity=52, wind_speed=4, observed_at=newer
    )

    assert first_created is True
    assert second_created is True
    assert second.pk != first.pk
    assert WeatherData.objects.count() == 2
    assert second.temperature == Decimal("22.00")


def test_row_inside_the_window_is_served_as_cache(db):
    WeatherData.objects.create(
        city="Madrid",
        temperature=Decimal("20.00"),
        humidity=50,
        wind_speed=Decimal("2.00"),
        timestamp=timezone.now(),
    )

    snapshot = snapshots.get_snapshot("Madrid")

    assert snapshot["source"] == snapshots.SOURCE_CACHE


def test_provider_failure_falls_back_to_the_database(db, monkeypatch):
    WeatherData.objects.create(
        city="Madrid",
        temperature=Decimal("20.00"),
        humidity=50,
        wind_speed=Decimal("2.00"),
        timestamp=timezone.now() - timedelta(hours=2),
    )

    def failing_fetch(city: str) -> open_meteo.Observation:
        raise open_meteo.ProviderUnavailable("provider down")

    monkeypatch.setattr(open_meteo, "fetch_current", failing_fetch)
    snapshot = snapshots.get_snapshot("Madrid")

    assert snapshot["source"] == snapshots.SOURCE_DB_FALLBACK
    assert snapshot["age_seconds"] >= 7000


def test_no_data_at_all_returns_none(db):
    # Con la red bloqueada el proveedor falla y no hay filas: nada que servir.
    assert snapshots.get_snapshot("Nowhere") is None


def test_provider_failure_is_cached_negatively(db, monkeypatch):
    calls: list[str] = []

    def failing_fetch(city: str) -> open_meteo.Observation:
        calls.append(city)
        raise open_meteo.ProviderUnavailable("provider down")

    monkeypatch.setattr(open_meteo, "fetch_current", failing_fetch)

    snapshots.get_snapshot("Madrid")
    snapshots.get_snapshot("Madrid")

    assert len(calls) == 1
    assert snapshots.is_negatively_cached("Madrid") is True


def test_successful_fetch_persists_and_broadcasts(db, monkeypatch):
    monkeypatch.setattr(open_meteo, "fetch_current", lambda city: _observation(city))

    broadcast: list[tuple[str, str]] = []
    monkeypatch.setattr(
        snapshots,
        "broadcast_observation",
        lambda row, source="live": broadcast.append((row.city, source)),
    )

    snapshot = snapshots.get_snapshot("Madrid")

    assert snapshot["source"] == snapshots.SOURCE_LIVE
    assert WeatherData.objects.filter(city="Madrid").count() == 1
    assert broadcast == [("Madrid", "live")]


def test_live_snapshot_carries_the_new_fields_end_to_end(db, monkeypatch):
    monkeypatch.setattr(open_meteo, "fetch_current", lambda city: _observation(city))
    monkeypatch.setattr(
        snapshots, "broadcast_observation", lambda row, source="live": None
    )

    live = snapshots.get_snapshot("Madrid")
    cached = snapshots.get_snapshot("Madrid")  # pasa por Redis/_hydrate

    assert live["feels_like"] == pytest.approx(24.1)
    assert live["pressure"] == pytest.approx(1012.3)
    assert live["condition"] == "Lluvia ligera"
    assert cached["source"] == snapshots.SOURCE_CACHE
    assert cached["feels_like"] == pytest.approx(24.1)
    assert cached["pressure"] == pytest.approx(1012.3)
    assert cached["condition"] == "Lluvia ligera"


def test_cache_entry_from_the_old_shape_hydrates_with_defaults(db):
    legacy = {
        "city": "Madrid",
        "temperature": "20.00",
        "humidity": 50,
        "wind_speed": "2.00",
        "timestamp": iso_z(timezone.now()),
    }
    cache.set(snapshots._snapshot_key("Madrid"), legacy, 30)

    snapshot = snapshots.get_snapshot("Madrid")

    assert snapshot["source"] == snapshots.SOURCE_CACHE
    assert snapshot["feels_like"] is None
    assert snapshot["pressure"] is None
    assert snapshot["condition"] == ""


def test_dedupe_window_return_is_not_broadcast_again(db, monkeypatch):
    broadcast: list[str] = []
    monkeypatch.setattr(
        snapshots, "broadcast_observation", lambda row, source="live": broadcast.append(row.city)
    )

    snapshots.persist_observation("Madrid", temperature=20, humidity=50, wind_speed=2)
    snapshots.persist_observation("Madrid", temperature=20, humidity=50, wind_speed=2)

    assert broadcast == ["Madrid"]


def test_refresh_city_does_not_extend_the_tracking_lease(db, monkeypatch):
    monkeypatch.setattr(open_meteo, "fetch_current", lambda city: _observation(city))

    snapshots.touch_tracked_city("Madrid")
    before = TrackedCity.objects.get(city="Madrid").last_requested_at

    snapshots.refresh_city("Madrid")

    after = TrackedCity.objects.get(city="Madrid").last_requested_at
    assert after == before


def test_tracked_cities_respects_the_window(db):
    snapshots.touch_tracked_city("Madrid")
    TrackedCity.objects.filter(city="Madrid").update(
        last_requested_at=timezone.now() - timedelta(minutes=60)
    )
    snapshots.touch_tracked_city("Lima")

    assert snapshots.tracked_cities() == ["Lima"]


@pytest.mark.django_db
def test_refresh_city_returns_none_on_provider_failure(monkeypatch):
    monkeypatch.setattr(
        open_meteo,
        "fetch_current",
        lambda city: (_ for _ in ()).throw(open_meteo.ProviderUnavailable("down")),
    )

    row, created = snapshots.refresh_city("Madrid")

    assert row is None
    assert created is False


def test_stale_provider_observation_is_cached_for_fetch_interval(db, monkeypatch):
    calls: list[str] = []

    def fetch_stale(city: str) -> open_meteo.Observation:
        calls.append(city)
        return open_meteo.Observation(
            city=city,
            temperature=Decimal("18.00"),
            humidity=60,
            wind_speed=Decimal("2.50"),
            observed_at=timezone.now() - timedelta(minutes=10),
        )

    monkeypatch.setattr(open_meteo, "fetch_current", fetch_stale)

    first = snapshots.get_snapshot("Madrid")
    second = snapshots.get_snapshot("Madrid")

    assert first["source"] == snapshots.SOURCE_LIVE
    assert second["source"] == snapshots.SOURCE_CACHE
    assert len(calls) == 1


def test_touch_tracked_city_merges_case_variants(db):
    snapshots.touch_tracked_city("Madrid")
    snapshots.touch_tracked_city("madrid")

    assert TrackedCity.objects.count() == 1
    assert TrackedCity.objects.get().city == "Madrid"


def test_fetch_persists_coordinates_without_extending_tracking_lease(db, monkeypatch):
    obs = open_meteo.Observation(
        city="Madrid",
        temperature=Decimal("21.40"),
        humidity=55,
        wind_speed=Decimal("3.10"),
        observed_at=timezone.now(),
        feels_like=Decimal("24.10"),
        pressure=Decimal("1012.30"),
        condition="Despejado",
        latitude=40.4168,
        longitude=-3.7038,
    )
    monkeypatch.setattr(open_meteo, "fetch_current", lambda city: obs)

    snapshots.touch_tracked_city("Madrid")
    before = TrackedCity.objects.get(city="Madrid").last_requested_at

    snapshots.refresh_city("Madrid")

    tracked = TrackedCity.objects.get(city="Madrid")
    assert tracked.last_requested_at == before
    assert tracked.latitude == pytest.approx(40.4168)
    assert tracked.longitude == pytest.approx(-3.7038)


# ----------------------------------------------------------------- forecast

def test_get_forecast_serializes_and_caches_slots(db, monkeypatch):
    calls: list[str] = []

    def fake_forecast(city: str) -> list[open_meteo.ForecastSlot]:
        calls.append(city)
        return [_slot(), _slot(hours_ahead=6, probability=60)]

    monkeypatch.setattr(open_meteo, "fetch_forecast", fake_forecast)

    first = snapshots.get_forecast("Madrid")
    second = snapshots.get_forecast("madrid")

    assert len(calls) == 1
    assert first == second
    assert set(first[0]) == {
        "timestamp",
        "date",
        "temperature",
        "humidity",
        "wind_speed",
        "precipitation_probability",
        "condition",
    }
    assert first[0]["timestamp"].endswith("Z")
    assert first[1]["precipitation_probability"] == 60


def test_get_forecast_degrades_to_empty_and_caches_the_failure(db, monkeypatch):
    calls: list[str] = []

    def failing(city: str) -> list[open_meteo.ForecastSlot]:
        calls.append(city)
        raise open_meteo.ProviderUnavailable("down")

    monkeypatch.setattr(open_meteo, "fetch_forecast", failing)

    assert snapshots.get_forecast("Madrid") == []
    assert snapshots.get_forecast("Madrid") == []
    assert len(calls) == 1


# ------------------------------------------------------------- recent hours

def test_get_recent_points_caches_without_persisting(db, monkeypatch):
    calls: list[tuple[str, int]] = []

    def fake_recent(city: str, *, hours: int, now=None):
        calls.append((city, hours))
        return [
            open_meteo.HourlyPoint(
                at=timezone.now() - timedelta(hours=1),
                temperature=Decimal("18.50"),
                humidity=60,
                wind_speed=Decimal("2.00"),
            )
        ]

    monkeypatch.setattr(open_meteo, "fetch_recent_hours", fake_recent)

    first = snapshots.get_recent_points("Madrid")
    second = snapshots.get_recent_points("madrid")

    assert calls == [("Madrid", 4)]
    assert first == second
    assert set(first[0]) == {"timestamp", "temperature", "humidity", "wind_speed"}
    assert first[0]["timestamp"].endswith("Z")
    # S4: los puntos estimados viven sólo en Redis, nunca en WeatherData.
    assert WeatherData.objects.count() == 0


def test_get_recent_points_degrades_to_empty(db, monkeypatch):
    def failing(city: str, *, hours: int, now=None):
        raise open_meteo.ProviderUnavailable("down")

    monkeypatch.setattr(open_meteo, "fetch_recent_hours", failing)

    assert snapshots.get_recent_points("Madrid") == []
    assert WeatherData.objects.count() == 0
