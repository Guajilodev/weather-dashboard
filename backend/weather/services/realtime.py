"""WebSocket fan-out for new weather observations.

Broadcasting is deliberately fire-and-forget. A persisted row is already
durable; if the channel layer is down or Redis hiccups, the correct behaviour is
to log and keep going, never to fail the request that stored the row. The client
recovers because it also polls the REST endpoints.
"""

from __future__ import annotations

import logging
from typing import Any

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

from weather.models import WeatherData
from weather.validation import age_seconds, iso_z

logger = logging.getLogger("weather.realtime")

WEATHER_GROUP = "weather"


def snapshot_payload(row: WeatherData, source: str) -> dict[str, Any]:
    """Wire format of one observation. Shared by HTTP responses and WS events."""
    return {
        "city": row.city,
        "temperature": float(row.temperature),
        "humidity": row.humidity,
        "wind_speed": float(row.wind_speed),
        "timestamp": iso_z(row.timestamp),
        "age_seconds": age_seconds(row.timestamp),
        "source": source,
    }


def broadcast_observation(row: WeatherData, source: str = "live") -> None:
    """Push one observation to every connected dashboard."""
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
        # Never let fan-out break a write path.
        logger.exception("broadcast failed city=%s", row.city)
    else:
        logger.info("broadcast sent city=%s timestamp=%s", row.city, row.timestamp)
