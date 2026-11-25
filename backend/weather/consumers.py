"""WebSocket consumer for the live weather feed."""

from __future__ import annotations

import logging

from channels.generic.websocket import AsyncJsonWebsocketConsumer

from weather.services.realtime import WEATHER_GROUP

logger = logging.getLogger("weather.consumer")


class WeatherConsumer(AsyncJsonWebsocketConsumer):
    """One group for every connected dashboard.

    A single group is the right shape at this size: each client watches two cities
    and filters the stream itself. Per-city groups ({city}) are the next step when
    many clients watch disjoint city sets; the trade-off is written down in the
    README rather than being silently over-engineered here.

    The socket is a one-way feed. Inbound frames cannot mutate anything: the REST
    API is the only write path, so there is no command surface to validate or
    authorise over the socket.
    """

    async def connect(self) -> None:
        await self.channel_layer.group_add(WEATHER_GROUP, self.channel_name)
        await self.accept()
        logger.info("ws connected channel=%s", self.channel_name)
        await self.send_json({"event": "welcome", "group": WEATHER_GROUP})

    async def disconnect(self, code: int) -> None:
        await self.channel_layer.group_discard(WEATHER_GROUP, self.channel_name)
        logger.info("ws disconnected channel=%s code=%s", self.channel_name, code)

    async def receive_json(self, content, **kwargs) -> None:
        # Application-level heartbeat: lets the client prove the socket is alive
        # without depending on proxy-level ping frames.
        if isinstance(content, dict) and content.get("event") == "ping":
            await self.send_json({"event": "pong"})

    async def weather_update(self, event: dict) -> None:
        """Handler for messages of type "weather.update" from the group."""
        await self.send_json(event)
