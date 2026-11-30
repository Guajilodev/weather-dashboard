import math
import random
import zlib
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from weather.models import WeatherData
from weather.services.open_meteo import weather_code_label
from weather.validation import normalize_city

STEP_MINUTES = 5

# Códigos WMO plausibles para el histórico sintético; las etiquetas salen del
# mismo vocabulario que el proveedor real (contrato de unidades).
_SEED_CODES_LIGHT = (0, 1, 2)
_SEED_CODES_VARIABLE = (2, 3, 61)
_SEED_CODES_WET = (61, 63, 80)


def _profile(city: str) -> tuple[float, float, float, float]:
    rng = random.Random(zlib.crc32(city.encode("utf-8")) & 0xFFFFFFFF)
    return (
        rng.uniform(12.0, 26.0),
        rng.uniform(3.0, 7.0),
        rng.uniform(45.0, 75.0),
        rng.uniform(1.5, 6.0),
    )


def _seed_condition(humidity: float, rng: random.Random) -> str:
    if humidity < 50.0:
        code = rng.choice(_SEED_CODES_LIGHT)
    elif humidity < 70.0:
        code = rng.choice(_SEED_CODES_VARIABLE)
    else:
        code = rng.choice(_SEED_CODES_WET)
    return weather_code_label(code)


class Command(BaseCommand):
    help = "Seed synthetic weather history for the demo, including the new detail fields (idempotent)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--cities",
            default="",
            help="Comma separated cities. Defaults to WEATHER_SEED_CITIES.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Seed even when the table already has rows.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if WeatherData.objects.exists() and not options["force"]:
            self.stdout.write(
                self.style.WARNING(
                    "WeatherData already has rows; skipping seed (use --force to add anyway)."
                )
            )
            return

        raw_cities = options["cities"].strip()
        cities = (
            [normalize_city(c) for c in raw_cities.split(",") if c.strip()]
            if raw_cities
            else [normalize_city(c) for c in settings.WEATHER_SEED_CITIES]
        )

        if not cities:
            self.stdout.write(self.style.ERROR("No cities to seed."))
            return

        hours = settings.WEATHER_SERIES_HOURS
        now = timezone.now().replace(second=0, microsecond=0)
        steps = int(hours * 60 / STEP_MINUTES)
        total = 0

        with transaction.atomic():
            for city in cities:
                base_temperature, amplitude, humidity_base, wind_base = _profile(city)
                rng = random.Random(zlib.crc32(city.encode("utf-8")) & 0xFFFFFFFF)

                batch = []
                for step in range(steps):
                    moment = now - timedelta(minutes=STEP_MINUTES * (steps - step))
                    hour_of_day = moment.hour + moment.minute / 60.0
                    swing = math.sin(2 * math.pi * (hour_of_day - 9.0) / 24.0)
                    temperature = base_temperature + amplitude * swing + rng.uniform(-0.6, 0.6)
                    humidity = humidity_base - 12.0 * swing + rng.uniform(-4.0, 4.0)
                    wind_speed = max(0.0, wind_base + rng.uniform(-1.2, 1.8))
                    # Aparente: el viento enfría y la humedad calienta levemente.
                    feels_like = (
                        temperature
                        - min(wind_speed, 12.0) * 0.28
                        + max(humidity - 60.0, 0.0) * 0.02
                        + rng.uniform(-0.5, 0.5)
                    )
                    pressure = 1013.0 + 9.0 * math.cos(2 * math.pi * (hour_of_day - 4.0) / 24.0) + rng.uniform(-4.0, 4.0)

                    batch.append(
                        WeatherData(
                            city=city,
                            temperature=round(temperature, 2),
                            humidity=int(min(100, max(0, round(humidity)))),
                            wind_speed=round(wind_speed, 2),
                            feels_like=round(feels_like, 2),
                            pressure=round(pressure, 2),
                            condition=_seed_condition(humidity, rng),
                            timestamp=moment,
                        )
                    )

                WeatherData.objects.bulk_create(batch, batch_size=500)
                total += len(batch)
                self.stdout.write(f"  seeded {len(batch):>4} synthetic rows for {city}")

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {total} synthetic observations across {len(cities)} cities "
                f"({hours}h at {STEP_MINUTES}min steps). These are NOT measured values."
            )
        )
