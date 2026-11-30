from datetime import timedelta, timezone as dt_timezone
from decimal import Decimal

import pytest
from django.utils import timezone

from weather.models import WeatherData

LIST_URL = "/api/weather/"
DASHBOARD_URL = "/api/dashboard-data/"
EXPORT_URL = "/api/weather/export/"


def _csv_rows(body: str) -> list[list[str]]:
    import csv as csv_module
    import io

    return list(csv_module.reader(io.StringIO(body)))


def test_list_is_paginated_and_next_link_keeps_filters(client, madrid_rows):
    response = client.get(LIST_URL, {"city": "Madrid", "page": 1, "page_size": 20})

    assert response.status_code == 200
    payload = response.json()

    assert payload["count"] == 45
    assert len(payload["results"]) == 20
    assert payload["previous"] is None
    assert "page=2" in payload["next"]
    assert "city=Madrid" in payload["next"]


def test_list_returns_floats_and_utc_timestamps(client, madrid_rows):
    row = client.get(LIST_URL, {"page_size": 1}).json()["results"][0]

    assert isinstance(row["temperature"], float)
    assert isinstance(row["wind_speed"], float)
    assert row["timestamp"].endswith("Z")


def test_list_rows_expose_the_contract_fields(client, two_cities_with_details):
    payload = client.get(LIST_URL, {"city": "Madrid", "page_size": 1}).json()
    row = payload["results"][0]

    assert set(row) == {
        "id",
        "city",
        "condition",
        "temperature",
        "feels_like",
        "humidity",
        "wind_speed",
        "pressure",
        "timestamp",
    }
    assert row["condition"] == "Despejado"
    assert row["feels_like"] == 21.5
    assert row["pressure"] == 1013.25


def test_list_rows_allow_null_details(client, madrid_rows):
    row = client.get(LIST_URL, {"page_size": 1}).json()["results"][0]

    assert row["feels_like"] is None
    assert row["pressure"] is None
    assert row["condition"] is None


def test_page_size_is_capped_server_side(client, db):
    WeatherData.objects.bulk_create(
        [
            WeatherData(
                city="Madrid",
                temperature=Decimal("20.00"),
                humidity=50,
                wind_speed=Decimal("2.00"),
                timestamp=timezone.now() - timedelta(minutes=index),
            )
            for index in range(120)
        ]
    )

    payload = client.get(LIST_URL, {"page_size": 1000}).json()

    assert payload["count"] == 120
    assert len(payload["results"]) == 100


def test_city_filter_is_case_insensitive(client, madrid_rows):
    payload = client.get(LIST_URL, {"city": "madrid"}).json()

    assert payload["count"] == 45


def test_city_filter_returns_identical_rows_for_every_spelling(
    client,
    madrid_rows,
):
    payloads = {
        spelling: client.get(LIST_URL, {"city": spelling, "page_size": 100}).json()
        for spelling in ("Madrid", "madrid", "MADRID", "mAdRiD")
    }

    reference = payloads["Madrid"]
    assert reference["count"] == 45

    for spelling, payload in payloads.items():
        assert payload["count"] == reference["count"], spelling
        assert [row["id"] for row in payload["results"]] == [
            row["id"] for row in reference["results"]
        ], spelling


def test_invalid_city_returns_the_error_envelope(client, db):
    response = client.get(LIST_URL, {"city": "<script>alert(1)</script>"})

    assert response.status_code == 400
    body = response.json()
    assert body["error"]["status"] == 400
    assert "detail" in body["error"]


def test_inverted_date_range_is_rejected(client, db):
    response = client.get(LIST_URL, {"from": "2026-05-02", "to": "2026-05-01"})

    assert response.status_code == 400


def test_dashboard_data_returns_both_cities_with_stats(client, two_cities):
    response = client.get(DASHBOARD_URL, {"cities": "Madrid,Lima"})

    assert response.status_code == 200
    payload = response.json()

    assert [item["city"] for item in payload["cities"]] == ["Madrid", "Lima"]
    for item in payload["cities"]:
        assert item["status"] == "ok"
        assert item["current"]["source"] == "db_fallback"
        assert item["stats"]["samples"] == 6

    assert "provider_configured" not in payload
    assert payload["degraded"] is True


def test_dashboard_series_is_downsampled_not_raw(client, two_cities):
    payload = client.get(DASHBOARD_URL, {"cities": "Madrid,Lima"}).json()

    assert payload["bucket_seconds"] >= 30
    assert len(payload["series"]) <= 2 * 200
    assert {"timestamp", "city", "temperature", "humidity", "wind_speed", "estimated"} <= set(
        payload["series"][0]
    )
    assert all(point["estimated"] is False for point in payload["series"])


def test_dashboard_includes_forecast_per_city(client, two_cities, monkeypatch):
    from weather.services import open_meteo

    def fake_forecast(city: str):
        at = (timezone.now() + timedelta(hours=3)).astimezone(dt_timezone.utc)
        return [
            open_meteo.ForecastSlot(
                at=at,
                local_date=at.date(),
                temperature=Decimal("22.00"),
                humidity=55,
                wind_speed=Decimal("3.00"),
                precipitation_probability=40,
                condition="Parcialmente nublado",
            )
        ]

    monkeypatch.setattr(open_meteo, "fetch_forecast", fake_forecast)

    payload = client.get(DASHBOARD_URL, {"cities": "Madrid,Lima"}).json()

    for item in payload["cities"]:
        slot = item["forecast"][0]
        assert set(slot) == {
            "timestamp",
            "temperature",
            "humidity",
            "wind_speed",
            "precipitation_probability",
            "condition",
        }
        assert slot["timestamp"].endswith("Z")
        assert slot["precipitation_probability"] == 40
        assert slot["condition"] == "Parcialmente nublado"


def test_dashboard_forecast_is_empty_when_provider_fails(client, two_cities, monkeypatch):
    from weather.services import open_meteo

    def failing(city: str):
        raise open_meteo.ProviderUnavailable("down")

    monkeypatch.setattr(open_meteo, "fetch_forecast", failing)

    payload = client.get(DASHBOARD_URL, {"cities": "Madrid"}).json()

    assert payload["cities"][0]["forecast"] == []


def test_dashboard_completes_sparse_series_with_estimated_hours(client, db, monkeypatch):
    from weather.services import open_meteo

    now = timezone.now()
    WeatherData.objects.create(
        city="Madrid",
        temperature=Decimal("20.00"),
        humidity=50,
        wind_speed=Decimal("2.00"),
        timestamp=now,
    )

    def fake_recent(city: str, *, hours: int, now=None):
        reference = now or timezone.now()
        return [
            open_meteo.HourlyPoint(
                at=(reference.astimezone(dt_timezone.utc) - timedelta(hours=step)).replace(minute=0, second=0, microsecond=0),
                temperature=Decimal("19.50"),
                humidity=60,
                wind_speed=Decimal("2.50"),
            )
            for step in range(1, hours + 1)
        ]

    monkeypatch.setattr(open_meteo, "fetch_recent_hours", fake_recent)

    payload = client.get(DASHBOARD_URL, {"cities": "Madrid"}).json()

    estimated = [point for point in payload["series"] if point["estimated"]]
    assert len(estimated) == 4
    assert {point["city"] for point in estimated} == {"Madrid"}
    assert all(point["timestamp"].endswith("Z") for point in estimated)
    # el punto original de la DB sigue marcado como no estimado
    assert len([p for p in payload["series"] if not p["estimated"]]) == 1
    # nunca se insertan en la tabla
    assert WeatherData.objects.count() == 1


def test_dashboard_estimated_points_are_served_from_cache(client, db, monkeypatch):
    from weather.services import open_meteo

    calls: list[str] = []

    def fake_recent(city: str, *, hours: int, now=None):
        calls.append(city)
        return [
            open_meteo.HourlyPoint(
                at=timezone.now() - timedelta(hours=1),
                temperature=Decimal("19.50"),
                humidity=60,
                wind_speed=Decimal("2.50"),
            )
        ]

    monkeypatch.setattr(open_meteo, "fetch_recent_hours", fake_recent)

    client.get(DASHBOARD_URL, {"cities": "Atlantis"})
    client.get(DASHBOARD_URL, {"cities": "atlantis"})

    assert calls == ["Atlantis"]


def test_dashboard_does_not_complete_well_populated_series(client, two_cities, monkeypatch):
    from weather.services import open_meteo

    def forbidden(city: str, *, hours: int, now=None):
        raise AssertionError("no debería consultarse la última hora si hay >= 2 filas")

    monkeypatch.setattr(open_meteo, "fetch_recent_hours", forbidden)

    payload = client.get(DASHBOARD_URL, {"cities": "Madrid,Lima"}).json()

    assert all(point["estimated"] is False for point in payload["series"])


def test_dashboard_fills_internal_gaps_with_estimated_hours(client, db, monkeypatch):
    from weather.services import open_meteo

    now = timezone.now().replace(minute=0, second=0, microsecond=0)
    # Two readings separated by a 5-hour gap -> internal gap > 90 min.
    WeatherData.objects.create(
        city="Madrid",
        temperature=Decimal("18.00"),
        humidity=55,
        wind_speed=Decimal("2.00"),
        timestamp=now - timedelta(hours=5),
    )
    WeatherData.objects.create(
        city="Madrid",
        temperature=Decimal("22.00"),
        humidity=50,
        wind_speed=Decimal("3.00"),
        timestamp=now,
    )

    def fake_recent(city: str, *, hours: int, now=None):
        reference = (now or timezone.now()).replace(minute=0, second=0, microsecond=0)
        return [
            open_meteo.HourlyPoint(
                at=reference - timedelta(hours=step),
                temperature=Decimal("19.50"),
                humidity=52,
                wind_speed=Decimal("2.50"),
            )
            for step in range(hours)
        ]

    monkeypatch.setattr(open_meteo, "fetch_recent_hours", fake_recent)

    payload = client.get(DASHBOARD_URL, {"cities": "Madrid"}).json()
    estimated = [p for p in payload["series"] if p["estimated"]]
    stored = [p for p in payload["series"] if not p["estimated"]]

    # Hours -4, -3, -2, -1 fall inside the 5-hour gap; -5 and 0 stay stored-only.
    assert len(stored) == 2
    assert len(estimated) == 4
    assert WeatherData.objects.count() == 2


def test_dashboard_tracks_requested_cities(client, two_cities):
    from weather.services import snapshots

    client.get(DASHBOARD_URL, {"cities": "Madrid"})

    assert "Madrid" in snapshots.tracked_cities()


def test_dashboard_unknown_city_reports_no_data(client, db):
    payload = client.get(DASHBOARD_URL, {"cities": "Atlantis"}).json()

    assert payload["cities"][0]["status"] == "no_data"
    assert payload["cities"][0]["current"] is None
    assert payload["cities"][0]["forecast"] == []


def test_dashboard_rejects_too_many_cities(client, db):
    response = client.get(DASHBOARD_URL, {"cities": "Aaa,Bbb,Ccc,Ddd"})

    assert response.status_code == 400


def test_csv_export_has_headers_and_quotes_formula_cells(client, db):
    WeatherData.objects.create(
        city="=cmd|calc",
        temperature=Decimal("20.00"),
        humidity=50,
        wind_speed=Decimal("2.00"),
        timestamp=timezone.now(),
    )

    response = client.get(EXPORT_URL)

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    assert "attachment" in response["Content-Disposition"]

    body = b"".join(response.streaming_content).decode()
    lines = body.strip().splitlines()
    assert lines[0] == (
        "id,city,condition,temperature,feels_like,humidity,wind_speed,pressure,timestamp"
    )
    assert "'=cmd|calc" in body


def test_csv_export_includes_the_new_fields(client, db):
    now = timezone.now()
    WeatherData.objects.create(
        city="Madrid",
        temperature=Decimal("20.00"),
        humidity=50,
        wind_speed=Decimal("2.00"),
        feels_like=Decimal("21.50"),
        pressure=Decimal("1013.25"),
        condition="Despejado",
        timestamp=now,
    )
    WeatherData.objects.create(
        city="Lima",
        temperature=Decimal("25.00"),
        humidity=70,
        wind_speed=Decimal("1.00"),
        timestamp=now,
    )

    body = b"".join(client.get(EXPORT_URL).streaming_content).decode()
    rows = {cells[1]: cells for cells in _csv_rows(body)}

    assert rows["Madrid"][2] == "Despejado"
    assert rows["Madrid"][4] == "21.50"
    assert rows["Madrid"][7] == "1013.25"
    assert rows["Lima"][2] == ""
    assert rows["Lima"][4] == ""
    assert rows["Lima"][7] == ""


def test_csv_export_rejects_invalid_city(client, db):
    response = client.get(EXPORT_URL, {"city": "' OR 1=1 --"})

    assert response.status_code == 400


def test_cities_endpoint_lists_distinct_names(client, two_cities):
    payload = client.get("/api/cities/").json()

    assert payload["cities"] == ["Lima", "Madrid"]
    assert payload["max_per_request"] >= 2


def test_csrf_endpoint_sets_the_cookie(client, db):
    response = client.get("/api/csrf/")

    assert response.status_code == 200
    assert "wd_csrf" in response.cookies


def test_health_deps_reports_each_dependency(client, db):
    payload = client.get("/api/health/deps/").json()

    for key in ("postgres", "redis", "provider", "pipeline"):
        assert key in payload
    assert "openweather" not in payload
    assert payload["provider"] == {"name": "Open-Meteo"}


def test_health_deps_survives_postgres_outage(client, monkeypatch):
    from weather.views import HealthDepsView

    monkeypatch.setattr(
        HealthDepsView,
        "_postgres",
        staticmethod(lambda: {"status": "down", "detail": "OperationalError"}),
    )

    response = client.get("/api/health/deps/")

    assert response.status_code == 200
    payload = response.json()
    assert payload["postgres"]["status"] == "down"
    assert payload["pipeline"]["tracked_cities"] == []
    assert payload["latest_observations"] == []


def test_dashboard_data_matches_city_case_insensitively(client, two_cities):
    payload = client.get(DASHBOARD_URL, {"cities": "madrid,MADRID"}).json()

    assert len(payload["cities"]) == 1
    assert payload["cities"][0]["city"] == "Madrid"
    assert payload["cities"][0]["stats"]["samples"] == 6
    assert len(payload["series"]) > 0


def test_csv_export_rejects_post_with_json_405(client, db):
    response = client.post(EXPORT_URL)

    assert response.status_code == 405
    assert response.json()["error"]["status"] == 405


def test_weather_list_date_filter_respects_tz_param(client, db):
    from datetime import datetime, timezone as dt_timezone

    WeatherData.objects.create(
        city="Bogotá",
        temperature=Decimal("16.00"),
        humidity=70,
        wind_speed=Decimal("2.00"),
        timestamp=datetime(2026, 11, 30, 1, 0, tzinfo=dt_timezone.utc),
    )

    utc_count = client.get(LIST_URL, {"from": "2026-11-29", "to": "2026-11-29"}).json()["count"]
    bogota_count = client.get(
        LIST_URL, {"from": "2026-11-29", "to": "2026-11-29", "tz": "America/Bogota"}
    ).json()["count"]
    invalid = client.get(LIST_URL, {"tz": "Invalid/Zone"})

    assert utc_count == 0
    assert bogota_count == 1
    assert invalid.status_code == 400


def test_city_search_returns_remote_suggestions_and_caches(client, db, settings, monkeypatch):
    from weather.services import open_meteo

    calls: list[str] = []

    def fake_search(query: str, *, limit: int = 6):
        calls.append(query)
        return [
            open_meteo.CitySuggestion(
                name="Maracaibo",
                state="Zulia",
                country="VE",
                latitude=10.6544,
                longitude=-71.6406,
            )
        ]

    monkeypatch.setattr(open_meteo, "search_cities", fake_search)

    first = client.get("/api/cities/search/", {"q": "marac"}).json()
    second = client.get("/api/cities/search/", {"q": "MARAC"}).json()

    assert len(calls) == 1
    assert first == second
    assert first["results"] == [
        {
            "name": "Maracaibo",
            "state": "Zulia",
            "country": "VE",
            "label": "Maracaibo, Zulia, VE",
        }
    ]


def test_city_search_falls_back_locally_when_provider_fails_and_rejects_invalid(
    client, two_cities, monkeypatch
):
    from weather.services import open_meteo

    monkeypatch.setattr(
        open_meteo,
        "search_cities",
        lambda query, limit=6: (_ for _ in ()).throw(open_meteo.ProviderUnavailable("down")),
    )

    short = client.get("/api/cities/search/", {"q": "m"}).json()
    local = client.get("/api/cities/search/", {"q": "mad"}).json()
    invalid = client.get("/api/cities/search/", {"q": "<script>"})

    assert short["results"] == []
    assert [item["name"] for item in local["results"]] == ["Madrid"]
    assert invalid.status_code == 400


def test_dashboard_and_cities_expose_coordinates_for_seeded_and_tracked_cities(client, two_cities):
    from weather.models import TrackedCity

    TrackedCity.objects.create(city="Customville", latitude=12.3456, longitude=-45.6789)

    cities_payload = client.get("/api/cities/").json()
    assert cities_payload["coordinates"]["Madrid"] == {"lat": 40.4168, "lon": -3.7038}
    assert cities_payload["coordinates"]["Lima"] == {"lat": -12.0464, "lon": -77.0428}
    assert cities_payload["coordinates"]["Customville"] == {"lat": 12.3456, "lon": -45.6789}

    dashboard_payload = client.get(DASHBOARD_URL, {"cities": "Madrid,Customville"}).json()
    by_city = {item["city"]: item["coordinates"] for item in dashboard_payload["cities"]}
    assert by_city["Madrid"] == {"lat": 40.4168, "lon": -3.7038}
    assert by_city["Customville"] == {"lat": 12.3456, "lon": -45.6789}


def test_dashboard_unknown_city_returns_null_coordinates(client, db):
    from weather.models import TrackedCity

    payload = client.get(DASHBOARD_URL, {"cities": "Atlantis"}).json()

    assert payload["cities"][0]["coordinates"] is None
    assert not TrackedCity.objects.filter(city__iexact="Atlantis").exists()
    assert "Atlantis" not in client.get("/api/cities/").json()["cities"]
