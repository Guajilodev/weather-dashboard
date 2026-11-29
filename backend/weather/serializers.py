from __future__ import annotations

from rest_framework import serializers

from weather.models import WeatherData
from weather.validation import iso_z


class IsoZDateTimeField(serializers.Field):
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
