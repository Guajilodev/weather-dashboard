"""Serializers.

The only job here is shape. Two details matter:

* Decimal -> float is explicit. DRF serialises DecimalField as a JSON string by
  default, which would hand the chart `"24.10"` instead of `24.1`.
* Timestamps are emitted as ISO-8601 with a `Z` suffix so the browser's `Date`
  parses them without guessing an offset.
"""

from __future__ import annotations

from rest_framework import serializers

from weather.models import WeatherData
from weather.validation import iso_z


class IsoZDateTimeField(serializers.Field):
    """UTC timestamp with a trailing Z."""

    def to_representation(self, value) -> str:
        return iso_z(value)

    def to_internal_value(self, data):  # pragma: no cover - read-only API
        raise serializers.ValidationError("Campo de solo lectura.")


class WeatherDataSerializer(serializers.ModelSerializer):
    temperature = serializers.FloatField()
    wind_speed = serializers.FloatField()
    timestamp = IsoZDateTimeField()

    class Meta:
        model = WeatherData
        fields = ["id", "city", "temperature", "humidity", "wind_speed", "timestamp"]
        read_only_fields = fields
