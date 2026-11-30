from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from weather.models import TrackedCity, WeatherData
from weather.services import openweather, snapshots


def _observation(city: str = "Madrid") -> openweather.Observation:
    return openweather.Observation(
        city=city,
        temperature=Decimal("21.40"),
        humidity=55,
        wind_speed=Decimal("3.10"),
        observed_at=timezone.now(),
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


def test_old_row_without_provider_falls_back_to_database(db, settings):
    settings.OPENWEATHER_API_KEY = ""
    WeatherData.objects.create(
        city="Madrid",
        temperature=Decimal("20.00"),
        humidity=50,
        wind_speed=Decimal("2.00"),
        timestamp=timezone.now() - timedelta(hours=2),
    )

    snapshot = snapshots.get_snapshot("Madrid")

    assert snapshot["source"] == snapshots.SOURCE_DB_FALLBACK
    assert snapshot["age_seconds"] >= 7000


def test_no_data_at_all_returns_none(db, settings):
    settings.OPENWEATHER_API_KEY = ""

    assert snapshots.get_snapshot("Nowhere") is None


def test_provider_failure_is_cached_negatively(db, settings, monkeypatch):
    settings.OPENWEATHER_API_KEY = "fake-key"
    calls: list[str] = []

    def failing_fetch(city: str) -> openweather.Observation:
        calls.append(city)
        raise openweather.ProviderUnavailable("provider down")

    monkeypatch.setattr(openweather, "fetch_current", failing_fetch)

    snapshots.get_snapshot("Madrid")
    snapshots.get_snapshot("Madrid")

    assert len(calls) == 1


def test_successful_fetch_persists_and_broadcasts(db, settings, monkeypatch):
    settings.OPENWEATHER_API_KEY = "fake-key"
    monkeypatch.setattr(openweather, "fetch_current", lambda city: _observation(city))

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


def test_dedupe_window_return_is_not_broadcast_again(db, settings, monkeypatch):
    settings.OPENWEATHER_API_KEY = "fake-key"
    monkeypatch.setattr(openweather, "fetch_current", lambda city: _observation(city))

    broadcast: list[str] = []
    monkeypatch.setattr(
        snapshots, "broadcast_observation", lambda row, source="live": broadcast.append(row.city)
    )

    snapshots.persist_observation("Madrid", temperature=20, humidity=50, wind_speed=2)
    snapshots.persist_observation("Madrid", temperature=20, humidity=50, wind_speed=2)

    assert broadcast == ["Madrid"]


def test_refresh_city_does_not_extend_the_tracking_lease(db, settings, monkeypatch):
    settings.OPENWEATHER_API_KEY = "fake-key"
    monkeypatch.setattr(openweather, "fetch_current", lambda city: _observation(city))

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
def test_refresh_city_returns_none_on_provider_failure(settings, monkeypatch):
    settings.OPENWEATHER_API_KEY = "fake-key"
    monkeypatch.setattr(
        openweather,
        "fetch_current",
        lambda city: (_ for _ in ()).throw(openweather.ProviderUnavailable("down")),
    )

    row, created = snapshots.refresh_city("Madrid")

    assert row is None
    assert created is False


def test_stale_provider_observation_is_cached_for_fetch_interval(db, settings, monkeypatch):
    settings.OPENWEATHER_API_KEY = "fake-key"
    calls: list[str] = []

    def fetch_stale(city: str) -> openweather.Observation:
        calls.append(city)
        return openweather.Observation(
            city=city,
            temperature=Decimal("18.00"),
            humidity=60,
            wind_speed=Decimal("2.50"),
            observed_at=timezone.now() - timedelta(minutes=10),
        )

    monkeypatch.setattr(openweather, "fetch_current", fetch_stale)

    first = snapshots.get_snapshot("Madrid")
    second = snapshots.get_snapshot("Madrid")

    assert first["source"] == snapshots.SOURCE_LIVE
    assert second["source"] == snapshots.SOURCE_CACHE
    assert len(calls) == 1


def test_unconfigured_provider_skips_negative_cache(db, settings):
    settings.OPENWEATHER_API_KEY = ""

    assert snapshots.get_snapshot("Madrid") is None
    assert snapshots.is_negatively_cached("Madrid") is False


def test_touch_tracked_city_merges_case_variants(db):
    snapshots.touch_tracked_city("Madrid")
    snapshots.touch_tracked_city("madrid")

    assert TrackedCity.objects.count() == 1
    assert TrackedCity.objects.get().city == "Madrid"


def test_parse_payload_extracts_optional_coordinates():
    parsed = openweather._parse_payload(
        {
            "main": {"temp": 22.5, "humidity": 55},
            "wind": {"speed": 3.2},
            "coord": {"lat": -34.6037, "lon": -58.3816},
        },
        "Buenos Aires",
    )

    assert parsed.latitude == pytest.approx(-34.6037)
    assert parsed.longitude == pytest.approx(-58.3816)


@pytest.mark.parametrize(
    "raw_coord",
    [
        None,
        "invalid",
        {"lat": 10},
        {"lat": True, "lon": 10},
        {"lat": float("nan"), "lon": 10},
        {"lat": float("inf"), "lon": 10},
        {"lat": 91.0, "lon": 0.0},
        {"lat": 0.0, "lon": -181.0},
    ],
)
def test_parse_coordinates_rejects_invalid_values(raw_coord):
    assert openweather._parse_coordinates({"coord": raw_coord}) == (None, None)


def test_fetch_persists_coordinates_without_extending_tracking_lease(db, settings, monkeypatch):
    settings.OPENWEATHER_API_KEY = "fake-key"
    obs = openweather.Observation(
        city="Madrid",
        temperature=Decimal("21.40"),
        humidity=55,
        wind_speed=Decimal("3.10"),
        observed_at=timezone.now(),
        latitude=40.4168,
        longitude=-3.7038,
    )
    monkeypatch.setattr(openweather, "fetch_current", lambda city: obs)

    snapshots.touch_tracked_city("Madrid")
    before = TrackedCity.objects.get(city="Madrid").last_requested_at

    snapshots.refresh_city("Madrid")

    tracked = TrackedCity.objects.get(city="Madrid")
    assert tracked.last_requested_at == before
    assert tracked.latitude == pytest.approx(40.4168)
    assert tracked.longitude == pytest.approx(-3.7038)
