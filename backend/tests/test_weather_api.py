"""HTTP contract tests for the weather API."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from weather.models import WeatherData

LIST_URL = "/api/weather/"
DASHBOARD_URL = "/api/dashboard-data/"
EXPORT_URL = "/api/weather/export/"


def test_list_is_paginated_and_next_link_keeps_filters(client, madrid_rows):
    response = client.get(LIST_URL, {"city": "Madrid", "page": 1, "page_size": 20})

    assert response.status_code == 200
    payload = response.json()

    # `count` is what AntD Table consumes as `total`: it must be the full match
    # count, not the size of the page.
    assert payload["count"] == 45
    assert len(payload["results"]) == 20
    assert payload["previous"] is None
    assert "page=2" in payload["next"]
    assert "city=Madrid" in payload["next"]


def test_list_returns_floats_and_utc_timestamps(client, madrid_rows):
    row = client.get(LIST_URL, {"page_size": 1}).json()["results"][0]

    # A Decimal serialised as a string would break the chart's arithmetic.
    assert isinstance(row["temperature"], float)
    assert isinstance(row["wind_speed"], float)
    assert row["timestamp"].endswith("Z")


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
    """Every spelling of one city must give the same count and the same rows.

    The functional index (UPPER(city), timestamp DESC) exists only so the
    existing `UPPER(city) = UPPER(%s) ORDER BY timestamp DESC` predicate is
    index-served. The SQL predicate is unchanged, so this pins the behaviour the
    index must not disturb: A3's history query stays case-insensitive while it
    gets faster.
    """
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
        # No provider key in tests, so the answer must be an honest fallback.
        assert item["current"]["source"] == "db_fallback"
        assert item["stats"]["samples"] == 6

    assert payload["provider_configured"] is False
    assert payload["degraded"] is True


def test_dashboard_series_is_downsampled_not_raw(client, two_cities):
    payload = client.get(DASHBOARD_URL, {"cities": "Madrid,Lima"}).json()

    # 24h at the configured bucket size must stay near 180 points per city, far
    # below the raw row count.
    assert payload["bucket_seconds"] >= 30
    assert len(payload["series"]) <= 2 * 200
    assert {"timestamp", "city", "temperature", "humidity", "wind_speed"} <= set(
        payload["series"][0]
    )


def test_dashboard_tracks_requested_cities(client, two_cities):
    from weather.services import snapshots

    client.get(DASHBOARD_URL, {"cities": "Madrid"})

    assert "Madrid" in snapshots.tracked_cities()


def test_dashboard_unknown_city_reports_no_data(client, db):
    payload = client.get(DASHBOARD_URL, {"cities": "Atlantis"}).json()

    assert payload["cities"][0]["status"] == "no_data"
    assert payload["cities"][0]["current"] is None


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
    assert lines[0] == "id,city,temperature,humidity,wind_speed,timestamp"
    # A leading = would be executed by a spreadsheet.
    assert "'=cmd|calc" in body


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
    assert "csrftoken" in response.cookies


def test_health_deps_reports_each_dependency(client, db):
    payload = client.get("/api/health/deps/").json()

    for key in ("postgres", "redis", "openweather", "pipeline"):
        assert key in payload
    assert payload["openweather"]["configured"] is False


@pytest.mark.django_db
def test_unknown_route_returns_404_json(client):
    response = client.get("/api/does-not-exist/")

    assert response.status_code == 404
