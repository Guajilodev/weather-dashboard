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
    settings.OPENWEATHER_API_KEY = ""
    settings.LLM_API_KEY = ""
    return settings


@pytest.fixture
def madrid_rows(db) -> list[WeatherData]:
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
