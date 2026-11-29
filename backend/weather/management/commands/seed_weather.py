from __future__ import annotations

import math
import random
import zlib
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from weather.models import WeatherData

HOURS_OF_HISTORY = 24
STEP_MINUTES = 5


def _profile(city: str) -> tuple[float, float, float, float]:
    rng = random.Random(zlib.crc32(city.encode("utf-8")) & 0xFFFFFFFF)
    base_temperature = rng.uniform(12.0, 26.0)
    amplitude = rng.uniform(3.0, 7.0)
    humidity_base = rng.uniform(45.0, 75.0)
    wind_base = rng.uniform(1.5, 6.0)
    return base_temperature, amplitude, humidity_base, wind_base


class Command(BaseCommand):
    help = "Seed synthetic weather history for the demo (idempotent)."

    def add_arguments(self, parser) -> None:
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

    def handle(self, *args, **options) -> None:
        if WeatherData.objects.exists() and not options["force"]:
            self.stdout.write(
                self.style.WARNING(
                    "WeatherData already has rows; skipping seed (use --force to add anyway)."
                )
            )
            return

        raw_cities = options["cities"].strip()
        cities = (
            [c.strip() for c in raw_cities.split(",") if c.strip()]
            if raw_cities
            else settings.WEATHER_SEED_CITIES
        )

        if not cities:
            self.stdout.write(self.style.ERROR("No cities to seed."))
            return

        now = timezone.now().replace(second=0, microsecond=0)
        steps = int(HOURS_OF_HISTORY * 60 / STEP_MINUTES)
        total = 0

        with transaction.atomic():
            for city in cities:
                base_temperature, amplitude, humidity_base, wind_base = _profile(city)
                rng = random.Random(zlib.crc32(city.encode("utf-8")) & 0xFFFFFFFF)

                batch = []
                for step in range(steps):
                    moment = now - timedelta(minutes=STEP_MINUTES * (steps - step))
                    hour_of_day = moment.hour + moment.minute / 60.0
                    # Daily cycle peaking mid-afternoon, plus bounded noise.
                    swing = math.sin(2 * math.pi * (hour_of_day - 9.0) / 24.0)
                    temperature = base_temperature + amplitude * swing + rng.uniform(-0.6, 0.6)
                    humidity = (
                        humidity_base
                        - 12.0 * swing
                        + rng.uniform(-4.0, 4.0)
                    )
                    wind_speed = max(0.0, wind_base + rng.uniform(-1.2, 1.8))

                    batch.append(
                        WeatherData(
                            city=city,
                            temperature=round(temperature, 2),
                            humidity=int(min(100, max(0, round(humidity)))),
                            wind_speed=round(wind_speed, 2),
                            timestamp=moment,
                        )
                    )

                WeatherData.objects.bulk_create(batch, batch_size=500)
                total += len(batch)
                self.stdout.write(f"  seeded {len(batch):>4} synthetic rows for {city}")

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {total} synthetic observations across {len(cities)} cities "
                f"({HOURS_OF_HISTORY}h at {STEP_MINUTES}min steps). These are NOT "
                f"measured values."
            )
        )
