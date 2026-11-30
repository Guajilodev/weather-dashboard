from datetime import datetime

from rest_framework import serializers

from weather.models import WeatherData
from weather.validation import iso_z


class IsoZDateTimeField(serializers.ReadOnlyField):
    def to_representation(self, value: datetime) -> str:
        return iso_z(value)


class WeatherDataSerializer(serializers.ModelSerializer):
    temperature = serializers.FloatField(read_only=True)
    wind_speed = serializers.FloatField(read_only=True)
    feels_like = serializers.FloatField(read_only=True)
    pressure = serializers.FloatField(read_only=True)
    timestamp = IsoZDateTimeField()

    class Meta:
        model = WeatherData
        fields = [
            "id",
            "city",
            "condition",
            "temperature",
            "feels_like",
            "humidity",
            "wind_speed",
            "pressure",
            "timestamp",
        ]
        read_only_fields = ["id", "city", "humidity"]
