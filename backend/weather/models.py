"""Weather domain models."""

from __future__ import annotations

from django.db import models
from django.db.models import F
from django.db.models.functions import Upper
from django.utils import timezone


class WeatherData(models.Model):
    """One weather observation for one city at one instant.

    The field set is exactly the one the brief requires (id, city, temperature,
    humidity, wind_speed, timestamp). No denormalised helpers, no pre-computed
    aggregates: history is the source of truth and aggregates are computed in
    SQL when needed.

    Two composite indexes serve the two hottest queries, and they are not
    interchangeable because the API filters the city case-insensitively:

      * `weather_upper_city_ts_desc` = (UPPER(city), timestamp DESC) serves
        "paginated history per city" -> WHERE city__iexact = %s, which compiles
        to `UPPER(city) = UPPER(%s) ORDER BY timestamp DESC`. A plain btree over
        `city` cannot answer that predicate, so without this functional index the
        planner has to sequential-scan and sort the whole table.
      * `weather_city_ts_desc` = (city, timestamp DESC) serves the exact-match
        paths (`WHERE city = %s ORDER BY timestamp DESC`, e.g. "latest row for
        this city"), where the comparison really is on the raw column.

    Madrid, madrid and MADRID select the same rows because the predicate is
    UPPER() = UPPER(); the index only mirrors that predicate, it never changes it.
    """

    city = models.CharField(max_length=80, db_index=True)
    temperature = models.DecimalField(max_digits=5, decimal_places=2)
    humidity = models.SmallIntegerField()
    wind_speed = models.DecimalField(max_digits=5, decimal_places=2)
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-timestamp"]
        verbose_name = "weather observation"
        verbose_name_plural = "weather observations"
        indexes = [
            models.Index(fields=["city", "-timestamp"], name="weather_city_ts_desc"),
            # Functional index matching the actual iexact predicate: the query is
            # `UPPER(city) = UPPER(%s) ORDER BY timestamp DESC`, so the index has
            # to be built over the same expression and the same ordering.
            models.Index(
                Upper("city"),
                F("timestamp").desc(),
                name="weather_upper_city_ts_desc",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(humidity__gte=0) & models.Q(humidity__lte=100),
                name="weather_humidity_between_0_and_100",
            ),
            models.CheckConstraint(
                condition=models.Q(wind_speed__gte=0),
                name="weather_wind_speed_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.city} @ {self.timestamp:%Y-%m-%d %H:%M} ({self.temperature} °C)"


class TrackedCity(models.Model):
    """A city the dashboard has asked for recently.

    Celery beat refreshes exactly these cities. That is the mechanism that makes
    the feed genuinely realtime: new rows arrive, and the WebSocket pushes them,
    without any request coming from the browser.

    `last_requested_at` doubles as the pruning policy: a city nobody looks at
    anymore simply falls outside the tracking window and stops consuming
    external API quota. No cleanup job, no TTL bookkeeping.
    """

    city = models.CharField(max_length=80, unique=True)
    last_requested_at = models.DateTimeField(default=timezone.now, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-last_requested_at"]
        verbose_name = "tracked city"
        verbose_name_plural = "tracked cities"
        indexes = [
            models.Index(fields=["last_requested_at"], name="tracked_last_req_desc"),
        ]

    def __str__(self) -> str:
        return f"{self.city} (last requested {self.last_requested_at:%H:%M:%S})"
