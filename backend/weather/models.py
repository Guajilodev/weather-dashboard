from django.db import models
from django.db.models import F
from django.db.models.functions import Upper
from django.utils import timezone


class WeatherData(models.Model):
    city = models.CharField(max_length=80)
    temperature = models.DecimalField(max_digits=5, decimal_places=2)
    humidity = models.SmallIntegerField()
    wind_speed = models.DecimalField(max_digits=5, decimal_places=2)
    feels_like = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    pressure = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    condition = models.CharField(max_length=40, null=True, blank=True)
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-timestamp", "-id"]
        indexes = [
            models.Index(fields=["city", "-timestamp"], name="weather_city_ts_desc"),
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
    city = models.CharField(max_length=80, unique=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    last_requested_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-last_requested_at"]
        indexes = [
            models.Index(fields=["-last_requested_at"], name="tracked_last_req_desc"),
        ]

    def __str__(self) -> str:
        return f"{self.city} (last requested {self.last_requested_at:%H:%M:%S})"
