"""Unit tests for the Open-Meteo provider service.

All network is mocked at the session level; nothing here hits open-meteo.com.
"""

from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

import pytest
import requests

from weather.services import open_meteo


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    @property
    def ok(self):
        return 200 <= self.status_code < 400

    def json(self):
        return self._payload


class FakeSession:
    """Hands out queued responses (or raises queued exceptions) per request."""

    def __init__(self, *items):
        self.items = list(items)
        self.calls: list[dict] = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": dict(params or {}), "timeout": timeout})
        item = self.items.pop(0) if self.items else FakeResponse(
            {"error": True, "reason": "respuesta agotada en el test"}
        )
        if isinstance(item, Exception):
            raise item
        return item


CURRENT = {
    "latitude": 40.4138,
    "longitude": -3.7069,
    "utc_offset_seconds": -10800,
    "current": {
        "time": "2026-01-15T13:00",
        "temperature_2m": 22.5,
        "relative_humidity_2m": 55,
        "apparent_temperature": 24.1,
        "pressure_msl": 1012.3,
        "weather_code": 61,
        "wind_speed_10m": 3.2,
    },
}

GEO_RESULTS = {
    "results": [
        {
            "name": "Madrid",
            "latitude": 40.4168,
            "longitude": -3.7038,
            "admin1": "Comunidad de Madrid",
            "country_code": "ES",
        }
    ]
}


def _naive_hourly_payload(local_start, hours, offset_seconds, *, code=None):
    times = [
        (local_start + timedelta(hours=step)).isoformat(timespec="minutes")
        for step in range(hours)
    ]
    code_value = 0 if code is None else code
    return {
        "utc_offset_seconds": offset_seconds,
        "hourly": {
            "time": times,
            "temperature_2m": [10.0 + 0.1 * step for step in range(hours)],
            "relative_humidity_2m": [50 + (step % 10) for step in range(hours)],
            "wind_speed_10m": [2.0 + 0.01 * step for step in range(hours)],
            "precipitation_probability": [3 * step % 100 for step in range(hours)],
            "weather_code": [
                (None if step == 7 else code_value) for step in range(hours)
            ],
        },
    }


# ---------------------------------------------------------------- unit labels

@pytest.mark.parametrize(
    ("code", "label"),
    [
        (0, "Despejado"),
        (1, "Mayormente despejado"),
        (2, "Parcialmente nublado"),
        (3, "Cubierto"),
        (45, "Niebla"),
        (51, "Llovizna ligera"),
        (61, "Lluvia ligera"),
        (65, "Lluvia intensa"),
        (75, "Nevada intensa"),
        (95, "Tormenta"),
        (96, "Tormenta con granizo"),
    ],
)
def test_weather_code_label_maps_wmo_codes_to_neutral_spanish(code, label):
    assert open_meteo.weather_code_label(code) == label


@pytest.mark.parametrize("raw", [None, 1234, "0", True, 2.5])
def test_weather_code_label_rejects_unknown_values(raw):
    assert open_meteo.weather_code_label(raw) == "Desconocido"


# ---------------------------------------------------------------- geocoding

def test_geocode_returns_canonical_data_and_caches(monkeypatch):
    session = FakeSession(FakeResponse(GEO_RESULTS))
    monkeypatch.setattr(open_meteo, "_SESSION", session)

    lat, lon, name = open_meteo.geocode("madrid")
    again = open_meteo.geocode("Madrid")

    assert lat == pytest.approx(40.4168)
    assert lon == pytest.approx(-3.7038)
    assert name == "Madrid"
    assert again == (lat, lon, name)
    assert len(session.calls) == 1


def test_geocode_unknown_city_raises_city_not_found(monkeypatch):
    monkeypatch.setattr(open_meteo, "_SESSION", FakeSession(FakeResponse({"results": []})))

    with pytest.raises(open_meteo.CityNotFound):
        open_meteo.geocode("Atlantis")


def test_geocode_rejects_invalid_city_names(monkeypatch):
    session = FakeSession(FakeResponse(GEO_RESULTS))
    monkeypatch.setattr(open_meteo, "_SESSION", session)

    with pytest.raises(open_meteo.CityNotFound):
        open_meteo.geocode("'; DROP TABLE weather_weatherdata; --")

    assert session.calls == []


@pytest.mark.parametrize(
    "container",
    [
        None,
        "invalid",
        {},
        {"latitude": 10},
        {"longitude": 10},
        {"latitude": True, "longitude": 10},
        {"latitude": float("nan"), "longitude": 10},
        {"latitude": float("inf"), "longitude": 10},
        {"latitude": 91.0, "longitude": 0.0},
        {"latitude": 0.0, "longitude": -181.0},
    ],
)
def test_parse_coordinates_rejects_invalid_values(container):
    assert open_meteo._parse_coordinates(container) == (None, None)


def test_parse_coordinates_accepts_valid_values():
    assert open_meteo._parse_coordinates(
        {"latitude": -34.6037, "longitude": -58.3816}
    ) == (-34.6037, -58.3816)


# ---------------------------------------------------------------- current

def test_fetch_current_maps_open_meteo_units_and_labels(monkeypatch):
    session = FakeSession(FakeResponse(CURRENT))
    monkeypatch.setattr(open_meteo, "_SESSION", session)
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (40.4168, -3.7038, "Madrid"))

    observation = open_meteo.fetch_current("Madrid")

    params = session.calls[0]["params"]
    assert params["wind_speed_unit"] == "ms"
    assert "pressure_msl" in params["current"]
    assert "apparent_temperature" in params["current"]
    assert observation.city == "Madrid"
    assert observation.temperature == Decimal("22.50")
    assert observation.humidity == 55
    assert observation.wind_speed == Decimal("3.20")
    assert observation.feels_like == Decimal("24.10")
    assert observation.pressure == Decimal("1012.30")
    assert observation.condition == "Lluvia ligera"
    # 13:00 local at UTC-3 => 16:00 UTC
    assert observation.observed_at == datetime(2026, 1, 15, 16, 0, tzinfo=dt_timezone.utc)
    assert observation.latitude == pytest.approx(40.4138)
    assert observation.longitude == pytest.approx(-3.7069)


def test_fetch_current_allows_missing_optional_values(monkeypatch):
    payload = {
        "utc_offset_seconds": 0,
        "current": {
            "time": "2026-01-15T13:00",
            "temperature_2m": 10.0,
            "relative_humidity_2m": 80,
            "apparent_temperature": None,
            "pressure_msl": None,
            "weather_code": 3,
            "wind_speed_10m": 0.0,
        },
    }
    monkeypatch.setattr(open_meteo, "_SESSION", FakeSession(FakeResponse(payload)))
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    observation = open_meteo.fetch_current("X")

    assert observation.feels_like is None
    assert observation.pressure is None
    assert observation.condition == "Cubierto"


def test_fetch_current_rejects_out_of_range(monkeypatch):
    payload = dict(CURRENT, current=dict(CURRENT["current"], temperature_2m=1234.0))
    monkeypatch.setattr(open_meteo, "_SESSION", FakeSession(FakeResponse(payload)))
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    with pytest.raises(open_meteo.InvalidProviderPayload):
        open_meteo.fetch_current("X")


def test_fetch_current_without_current_block_is_invalid(monkeypatch):
    monkeypatch.setattr(
        open_meteo, "_SESSION", FakeSession(FakeResponse({"latitude": 1, "longitude": 2}))
    )
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    with pytest.raises(open_meteo.InvalidProviderPayload):
        open_meteo.fetch_current("X")


def test_fetch_current_propagates_city_not_found_from_geocode(monkeypatch):
    def raise_not_found(city):
        raise open_meteo.CityNotFound("no existe")

    monkeypatch.setattr(open_meteo, "geocode", raise_not_found)

    with pytest.raises(open_meteo.CityNotFound):
        open_meteo.fetch_current("Atlantis")


# ---------------------------------------------------------------- forecast

def test_fetch_forecast_returns_future_three_hour_slots_capped_at_five_days(monkeypatch):
    local_start = datetime(2026, 1, 15, 0, 0)
    payload = _naive_hourly_payload(local_start, 24 * 7, 3600)
    session = FakeSession(FakeResponse(payload))
    monkeypatch.setattr(open_meteo, "_SESSION", session)
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (40.4168, -3.7038, "Madrid"))

    now = datetime(2026, 1, 15, 9, 30, tzinfo=dt_timezone.utc)  # 10:30 local (UTC+1)
    slots = open_meteo.fetch_forecast("Madrid", now=now)

    params = session.calls[0]["params"]
    assert params["wind_speed_unit"] == "ms"
    assert params["forecast_days"] >= 6
    assert "precipitation_probability" in params["hourly"]
    assert "weather_code" in params["hourly"]

    assert slots, "el pronóstico no puede venir vacío"
    assert len(slots) <= open_meteo.FORECAST_SLOTS == 40
    assert all(slot.at > now for slot in slots)
    for slot in slots:
        local = slot.at + timedelta(seconds=3600)
        assert local.minute == 0
        assert local.hour % 3 == 0
    assert slots[0].at == datetime(2026, 1, 15, 11, 0, tzinfo=dt_timezone.utc)
    assert slots[0].local_date == date(2026, 1, 15)
    assert slots[0].temperature == Decimal("11.20")
    assert slots[0].humidity == 52
    assert slots[0].wind_speed == Decimal("2.12")
    assert slots[0].precipitation_probability == 36
    assert slots[0].condition == "Despejado"


def test_fetch_forecast_treats_null_code_and_probability(monkeypatch):
    local_start = datetime(2026, 1, 15, 0, 0)
    payload = _naive_hourly_payload(local_start, 24 * 7, 0, code=61)
    payload["hourly"]["precipitation_probability"][6] = None  # 06:00 local, dentro de la ventana
    payload["hourly"]["precipitation_probability"][-1] = None
    monkeypatch.setattr(open_meteo, "_SESSION", FakeSession(FakeResponse(payload)))
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    now = datetime(2026, 1, 15, 1, 5, tzinfo=dt_timezone.utc)  # 01:05 local
    slots = open_meteo.fetch_forecast("X", now=now)

    assert slots[0].condition == "Lluvia ligera"
    assert slots[1].at == datetime(2026, 1, 15, 6, 0, tzinfo=dt_timezone.utc)
    assert slots[1].precipitation_probability == 0
    assert all(
        isinstance(slot.precipitation_probability, int) and 0 <= slot.precipitation_probability <= 100
        for slot in slots
    )


def test_fetch_forecast_empty_response_is_invalid(monkeypatch):
    payload = {
        "utc_offset_seconds": 0,
        "hourly": {"time": [], "temperature_2m": [], "relative_humidity_2m": [],
                   "wind_speed_10m": [], "precipitation_probability": [], "weather_code": []},
    }
    monkeypatch.setattr(open_meteo, "_SESSION", FakeSession(FakeResponse(payload)))
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    with pytest.raises(open_meteo.InvalidProviderPayload):
        open_meteo.fetch_forecast("X", now=datetime(2026, 1, 15, tzinfo=dt_timezone.utc))


# ---------------------------------------------------------------- recent hours

def test_fetch_recent_hours_returns_completed_hours_in_window(monkeypatch):
    now = datetime(2026, 1, 15, 12, 20, tzinfo=dt_timezone.utc)
    payload = _naive_hourly_payload(datetime(2026, 1, 15, 0, 0), 30, 0)
    session = FakeSession(FakeResponse(payload))
    monkeypatch.setattr(open_meteo, "_SESSION", session)
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    points = open_meteo.fetch_recent_hours("X", hours=4, now=now)

    params = session.calls[0]["params"]
    assert params["past_days"] >= 1
    assert params["wind_speed_unit"] == "ms"
    assert [point.at for point in points] == [
        datetime(2026, 1, 15, hour, 0, tzinfo=dt_timezone.utc) for hour in (9, 10, 11, 12)
    ]
    assert points[0].temperature == Decimal("10.90")
    assert points[0].humidity == 59
    assert points[0].wind_speed == Decimal("2.09")


def test_fetch_recent_hours_skips_null_rows(monkeypatch):
    now = datetime(2026, 1, 15, 12, 20, tzinfo=dt_timezone.utc)
    payload = _naive_hourly_payload(datetime(2026, 1, 15, 0, 0), 30, 0)
    payload["hourly"]["temperature_2m"][10] = None  # 10:00 UTC
    monkeypatch.setattr(open_meteo, "_SESSION", FakeSession(FakeResponse(payload)))
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    points = open_meteo.fetch_recent_hours("X", hours=4, now=now)

    assert [point.at for point in points] == [
        datetime(2026, 1, 15, hour, 0, tzinfo=dt_timezone.utc) for hour in (9, 11, 12)
    ]


# ---------------------------------------------------------------- history details

def test_fetch_hourly_details_clamps_window_and_parses_rows(monkeypatch):
    now = datetime(2026, 1, 15, 12, 0, tzinfo=dt_timezone.utc)
    since = now - timedelta(days=3)
    payload = {
        "utc_offset_seconds": 0,
        "hourly": {
            "time": [
                "2026-01-12T12:00",
                "2026-01-12T13:00",
                "2026-01-15T11:00",
                "2026-01-15T12:00",
            ],
            "apparent_temperature": [18.4, None, 19.1, 18.9],
            "pressure_msl": [1012.5, 1012.0, 1011.5, 1011.0],
            "weather_code": [0, 2, None, 95],
        },
    }
    session = FakeSession(FakeResponse(payload))
    monkeypatch.setattr(open_meteo, "_SESSION", session)
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    details = open_meteo.fetch_hourly_details("X", since=since, now=now)

    params = session.calls[0]["params"]
    assert params["past_days"] == 5
    assert "apparent_temperature" in params["hourly"]
    assert "pressure_msl" in params["hourly"]
    assert "weather_code" in params["hourly"]

    assert [d.at for d in details] == [
        datetime(2026, 1, 12, 12, 0, tzinfo=dt_timezone.utc),
        datetime(2026, 1, 12, 13, 0, tzinfo=dt_timezone.utc),
        datetime(2026, 1, 15, 11, 0, tzinfo=dt_timezone.utc),
        datetime(2026, 1, 15, 12, 0, tzinfo=dt_timezone.utc),
    ]
    assert details[0].feels_like == Decimal("18.40")
    assert details[0].condition == "Despejado"
    assert details[1].feels_like is None
    assert details[1].pressure == Decimal("1012.00")
    assert details[2].condition is None
    assert details[3].condition == "Tormenta"


def test_fetch_hourly_details_caps_past_days_at_ninety_two(monkeypatch):
    now = datetime(2026, 4, 1, 0, 0, tzinfo=dt_timezone.utc)
    session = FakeSession(FakeResponse({"utc_offset_seconds": 0, "hourly": {"time": []}}))
    monkeypatch.setattr(open_meteo, "_SESSION", session)
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    with pytest.raises(open_meteo.InvalidProviderPayload):
        open_meteo.fetch_hourly_details("X", since=now - timedelta(days=400), now=now)

    assert session.calls[0]["params"]["past_days"] == 92


def test_fetch_hourly_details_without_rows_is_invalid(monkeypatch):
    payload = {
        "utc_offset_seconds": 0,
        "hourly": {"time": [], "apparent_temperature": [], "pressure_msl": [], "weather_code": []},
    }
    monkeypatch.setattr(open_meteo, "_SESSION", FakeSession(FakeResponse(payload)))
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    with pytest.raises(open_meteo.InvalidProviderPayload):
        open_meteo.fetch_hourly_details(
            "X",
            since=datetime(2026, 1, 12, 0, 0, tzinfo=dt_timezone.utc),
            now=datetime(2026, 1, 15, 0, 0, tzinfo=dt_timezone.utc),
        )


# ---------------------------------------------------------------- search

def test_search_cities_returns_suggestions(monkeypatch):
    session = FakeSession(FakeResponse(GEO_RESULTS))
    monkeypatch.setattr(open_meteo, "_SESSION", session)

    results = open_meteo.search_cities("mad", limit=6)

    assert results == [
        open_meteo.CitySuggestion(
            name="Madrid",
            state="Comunidad de Madrid",
            country="ES",
            latitude=40.4168,
            longitude=-3.7038,
        )
    ]
    assert session.calls[0]["params"]["name"] == "mad"


def test_search_cities_dedupes_and_truncates(monkeypatch):
    payload = {
        "results": [
            {"name": "Madrid", "latitude": 40.4168, "longitude": -3.7038, "country_code": "ES"},
            {"name": "madrid", "latitude": 4.4, "longitude": -74.4, "country_code": "CO"},
            {"name": "Logroño", "latitude": 42.4, "longitude": -2.4, "country_code": "ES"},
        ]
    }
    monkeypatch.setattr(open_meteo, "_SESSION", FakeSession(FakeResponse(payload)))

    results = open_meteo.search_cities("madrid", limit=2)

    assert [item.name for item in results] == ["Madrid", "Logroño"]


def test_search_cities_invalid_payload(monkeypatch):
    monkeypatch.setattr(open_meteo, "_SESSION", FakeSession(FakeResponse("no es objeto")))

    with pytest.raises(open_meteo.InvalidProviderPayload):
        open_meteo.search_cities("madrid")


# ---------------------------------------------------------------- transport

def test_request_retries_timeouts_and_succeeds(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(open_meteo.time, "sleep", sleeps.append)
    session = FakeSession(
        requests.Timeout("boom"), FakeResponse({"results": [{"name": "X", "latitude": 1.0, "longitude": 2.0}]})
    )
    monkeypatch.setattr(open_meteo, "_SESSION", session)

    suggestions = open_meteo.search_cities("x")

    assert len(session.calls) == 2
    assert len(sleeps) == 1
    assert suggestions[0].name == "X"


def test_request_gives_up_after_two_timeouts(monkeypatch):
    monkeypatch.setattr(open_meteo.time, "sleep", lambda value: None)
    session = FakeSession(requests.Timeout("boom"), requests.Timeout("boom"))
    monkeypatch.setattr(open_meteo, "_SESSION", session)

    with pytest.raises(open_meteo.ProviderUnavailable):
        open_meteo.search_cities("x")


def test_rate_limit_is_provider_unavailable_without_retry(monkeypatch):
    session = FakeSession(FakeResponse({}, status_code=429))
    monkeypatch.setattr(open_meteo, "_SESSION", session)
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    with pytest.raises(open_meteo.ProviderUnavailable):
        open_meteo.fetch_current("X")

    assert len(session.calls) == 1


def test_server_errors_are_retried_then_reported(monkeypatch):
    monkeypatch.setattr(open_meteo.time, "sleep", lambda value: None)
    session = FakeSession(
        FakeResponse({"error": True}, status_code=502),
        FakeResponse({"error": True}, status_code=502),
    )
    monkeypatch.setattr(open_meteo, "_SESSION", session)
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    with pytest.raises(open_meteo.ProviderUnavailable):
        open_meteo.fetch_current("X")

    assert len(session.calls) == 2


def test_non_json_body_is_invalid_payload(monkeypatch):
    class BrokenJson(FakeResponse):
        def json(self):
            raise ValueError("no json")

    monkeypatch.setattr(open_meteo, "_SESSION", FakeSession(BrokenJson({})))
    monkeypatch.setattr(open_meteo, "geocode", lambda city: (1.0, 2.0, "X"))

    with pytest.raises(open_meteo.InvalidProviderPayload):
        open_meteo.fetch_current("X")


def test_no_credentials_are_ever_sent(monkeypatch):
    session = FakeSession(
        FakeResponse(GEO_RESULTS),
        FakeResponse(CURRENT),
        FakeResponse(_naive_hourly_payload(datetime(2026, 1, 15), 48, 0)),
    )
    monkeypatch.setattr(open_meteo, "_SESSION", session)

    open_meteo.geocode("madrid")
    open_meteo.fetch_current("madrid")
    open_meteo.fetch_forecast("madrid", now=datetime(2026, 1, 15, 1, 0, tzinfo=dt_timezone.utc))

    for call in session.calls:
        forbidden = {"appid", "apikey", "api_key", "key", "token"}
        assert not forbidden & set(call["params"]), call["params"]


def test_requests_use_the_configured_timeout(monkeypatch, settings):
    settings.OPEN_METEO_TIMEOUT_SECONDS = 7.5
    session = FakeSession(FakeResponse(GEO_RESULTS))
    monkeypatch.setattr(open_meteo, "_SESSION", session)

    open_meteo.geocode("madrid")

    assert session.calls[0]["timeout"] == 7.5
