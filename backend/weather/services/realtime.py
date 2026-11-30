import logging
from typing import Any

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from weather.models import WeatherData
from weather.validation import age_seconds, iso_z

logger = logging.getLogger("weather.realtime")

WEATHER_GROUP = "weather"
SOURCE_LIVE = "live"


def _opt_float(value) -> float | None:
    return None if value is None else float(value)


def snapshot_payload(row: WeatherData, source: str) -> dict[str, Any]:
    return {
        "city": row.city,
        "temperature": float(row.temperature),
        "humidity": row.humidity,
        "wind_speed": float(row.wind_speed),
        "feels_like": _opt_float(row.feels_like),
        "pressure": _opt_float(row.pressure),
        "condition": row.condition or "",
        "timestamp": iso_z(row.timestamp),
        "age_seconds": age_seconds(row.timestamp),
        "source": source,
    }


def broadcast_observation(row: WeatherData, source: str = SOURCE_LIVE) -> None:
    channel_layer = get_channel_layer()
    if channel_layer is None:
        logger.warning("no channel layer configured; skipping broadcast")
        return

    message = {
        "type": "weather.update",
        "event": "weather.update",
        "payload": snapshot_payload(row, source),
    }

    try:
        async_to_sync(channel_layer.group_send)(WEATHER_GROUP, message)
    except Exception:
        logger.exception("broadcast failed city=%s", row.city)
    else:
        logger.info("broadcast sent city=%s timestamp=%s", row.city, row.timestamp)
