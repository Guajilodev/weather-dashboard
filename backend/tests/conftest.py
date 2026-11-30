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
    settings.LLM_API_KEY = ""
    return settings


@pytest.fixture(autouse=True)
def block_provider_network(monkeypatch):
    """La suite nunca toca la red: cada test mocka las funciones del proveedor
    o depende explícitamente del fallback por fallo de proveedor."""
    from weather.services import open_meteo

    class _BlockedSession:
        def get(self, *args, **kwargs):
            raise open_meteo.ProviderUnavailable("red bloqueada en tests")

    monkeypatch.setattr(open_meteo, "_SESSION", _BlockedSession())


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


@pytest.fixture
def two_cities_with_details(db) -> None:
    now = timezone.now()

    def rows(city: str, temperature: str, humidity: int, wind: str, feels: str, pressure: str, condition: str):
        return [
            WeatherData(
                city=city,
                temperature=Decimal(temperature),
                humidity=humidity,
                wind_speed=Decimal(wind),
                feels_like=Decimal(feels),
                pressure=Decimal(pressure),
                condition=condition,
                timestamp=now - timedelta(minutes=10 * (index + 1)),
            )
            for index in range(6)
        ]

    WeatherData.objects.bulk_create(
        rows("Madrid", "20.00", 50, "3.00", "21.50", "1013.25", "Despejado")
        + rows("Lima", "25.00", 70, "1.00", "26.80", "1015.75", "Lluvia ligera")
    )
