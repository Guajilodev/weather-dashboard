"""Shared fixtures.

Two isolation decisions worth stating:

* The cache is swapped for an in-process one. Tests must not read or write the
  Redis keyspace the running application is using.
* The channel layer is deliberately NOT swapped. Channels caches layer instances
  in a module-level manager that does not listen to Django's setting_changed
  signal, so overriding CHANNEL_LAYERS per test would be a lie: the first test
  would win and the rest would silently share it. The real Redis layer is used
  instead, which also exercises the actual configuration.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone

from weather.models import WeatherData


@pytest.fixture(autouse=True)
def isolated_cache():
    """Hermetic cache for every test.

    Two details, both learned the hard way from a red run:

    * `override_settings` is used instead of pytest-django's `settings` fixture
      because only the former emits Django's `setting_changed` signal, which is
      what makes the `django.core.cache.cache` proxy resolve to the new backend.
    * `cache.clear()` is still required. Django's LocMemCache keeps its store in
      a module-level dict shared by every instance with the same configuration,
      so a fresh override does not imply a fresh store. Without the clear, a
      snapshot cached by one test is served to the next one -- which is exactly
      how the first run of this suite produced a bogus `source="cache"`.
    """
    with override_settings(
        CACHES={
            "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
        }
    ):
        cache.clear()
        yield
        cache.clear()


@pytest.fixture(autouse=True)
def no_ambient_credentials(settings):
    """The suite must not depend on the developer's environment.

    Once a real key landed in the local env file, two tests that asserted
    "provider not configured" started failing -- not because the code changed,
    but because the machine did. A test whose outcome depends on what happens to
    be exported is not a test. Every case that wants a provider sets its own key
    explicitly and monkeypatches the HTTP client.
    """
    settings.OPENWEATHER_API_KEY = ""
    settings.LLM_API_KEY = ""
    return settings


@pytest.fixture
def madrid_rows(db) -> list[WeatherData]:
    """45 observations, 10 minutes apart, newest first."""
    now = timezone.now()
    rows = [
        WeatherData(
            city="Madrid",
            temperature=Decimal(f"{15 + (index % 10)}.50"),
            humidity=40 + (index % 20),
            wind_speed=Decimal(f"{2 + (index % 5)}.25"),
            timestamp=now - timedelta(minutes=10 * index),
        )
        for index in range(45)
    ]
    return WeatherData.objects.bulk_create(rows)


@pytest.fixture
def two_cities(db) -> None:
    """Six observations per city, all older than the refresh window.

    Deliberately stale: with no provider key configured, the honest answer for
    these cities is `db_fallback`, which is the path the API tests pin.
    """
    now = timezone.now()
    WeatherData.objects.bulk_create(
        [
            WeatherData(
                city="Madrid",
                temperature=Decimal("20.00"),
                humidity=50,
                wind_speed=Decimal("3.00"),
                timestamp=now - timedelta(minutes=10 * (index + 1)),
            )
            for index in range(6)
        ]
        + [
            WeatherData(
                city="Lima",
                temperature=Decimal("25.00"),
                humidity=70,
                wind_speed=Decimal("1.00"),
                timestamp=now - timedelta(minutes=10 * (index + 1)),
            )
            for index in range(6)
        ]
    )
