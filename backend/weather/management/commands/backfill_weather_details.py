"""Backfill de los campos nuevos (S5).

Completa `feels_like`, `pressure` y `condition` de las filas ya guardadas con
valores horarios REALES de Open-Meteo, emparejando cada fila con la hora más
cercana. La migración aporta sólo columnas anulables; los datos llegan acá,
fuera del ciclo de migración (decisión L5).
"""

from bisect import bisect_left
from datetime import datetime, timedelta
from typing import Any

from django.core.management.base import BaseCommand

from weather.models import WeatherData
from weather.services import open_meteo

# Una fila sólo se completa si la hora más cercana está dentro de este rango;
# más allá, el valor horario ya no representa a la observación.
MAX_MATCH_GAP = timedelta(minutes=90)


def _nearest(details: list[open_meteo.HourlyDetail], moment: datetime) -> open_meteo.HourlyDetail | None:
    if not details:
        return None
    times = [detail.at for detail in details]
    index = bisect_left(times, moment)
    candidates = {max(index - 1, 0), min(index, len(details) - 1)}
    best = min(
        candidates,
        key=lambda i: abs((times[i] - moment).total_seconds()),
    )
    if abs(times[best] - moment) > MAX_MATCH_GAP:
        return None
    return details[best]


class Command(BaseCommand):
    help = (
        "Completa feels_like, pressure y condition de las filas guardadas con "
        "valores horarios reales de Open-Meteo (hora más cercana por fila)."
    )

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--cities",
            default="",
            help="Ciudades separadas por coma. Por defecto, todas las que tienen filas.",
        )
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Reescribe también los campos que ya tienen valor.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        raw_cities = str(options["cities"]).strip()
        if raw_cities:
            cities = [chunk.strip() for chunk in raw_cities.split(",") if chunk.strip()]
        else:
            cities = sorted({row["city"] for row in WeatherData.objects.values("city").distinct()})

        if not cities:
            self.stdout.write(
                self.style.WARNING("No hay filas en WeatherData para completar.")
            )
            return

        overwrite = bool(options["overwrite"])
        updated = 0
        skipped_complete = 0
        failed = 0

        for city in cities:
            rows = list(
                WeatherData.objects.filter(city__iexact=city).order_by("timestamp", "id")
            )
            if not rows:
                self.stdout.write(self.style.WARNING(f"  {city}: sin filas en la base."))
                continue

            pending = [
                row
                for row in rows
                if overwrite
                or row.feels_like is None
                or row.pressure is None
                or not row.condition
            ]
            if not pending:
                self.stdout.write(
                    f"  {city}: {len(rows)} filas ya completas (usa --overwrite para reescribir)."
                )
                skipped_complete += len(rows)
                continue

            try:
                details = open_meteo.fetch_hourly_details(
                    city, since=min(row.timestamp for row in pending)
                )
            except open_meteo.CityNotFound as exc:
                self.stdout.write(
                    self.style.WARNING(f"  {city}: el proveedor no reconoce la ciudad ({exc}).")
                )
                failed += len(pending)
                continue
            except open_meteo.OpenMeteoError as exc:
                self.stdout.write(
                    self.style.WARNING(f"  {city}: proveedor indisponible ({exc}).")
                )
                failed += len(pending)
                continue

            touched: list[WeatherData] = []
            for row in pending:
                match = _nearest(details, row.timestamp)
                if match is None:
                    continue
                changed = False
                for field, value in (
                    ("feels_like", match.feels_like),
                    ("pressure", match.pressure),
                    ("condition", match.condition),
                ):
                    if value is None or value == "":
                        continue
                    if overwrite or getattr(row, field) in (None, ""):
                        setattr(row, field, value)
                        changed = True
                if changed:
                    touched.append(row)

            if touched:
                WeatherData.objects.bulk_update(
                    touched, ["feels_like", "pressure", "condition"], batch_size=500
                )
            updated += len(touched)
            self.stdout.write(
                f"  {city}: {len(touched)}/{len(pending)} filas completadas "
                f"({len(details)} horas reales disponibles)."
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Backfill: {updated} filas actualizadas, "
                f"{skipped_complete} ya completas, {failed} sin completar."
            )
        )
