"""WebSocket tests against the real ASGI application.

The consumer is exercised through `config.asgi.application`, so the Origin
validation, the routing table and the channel layer configuration are all part of
what is being tested -- not just the consumer class in isolation.
"""

from __future__ import annotations

from decimal import Decimal

from asgiref.sync import async_to_sync, sync_to_async
from channels.testing import WebsocketCommunicator

from config.asgi import application
from weather.services.snapshots import persist_observation

ORIGIN = [(b"origin", b"http://localhost")]


def test_connect_sends_welcome(db):
    async def scenario():
        communicator = WebsocketCommunicator(application, "/ws/weather/", headers=ORIGIN)
        connected, _ = await communicator.connect()
        assert connected is True
        message = await communicator.receive_json_from(timeout=5)
        await communicator.disconnect()
        return message

    message = async_to_sync(scenario)()

    assert message["event"] == "welcome"


def test_persisted_observation_is_pushed_to_clients(db):
    async def scenario():
        communicator = WebsocketCommunicator(application, "/ws/weather/", headers=ORIGIN)
        await communicator.connect()
        await communicator.receive_json_from(timeout=5)  # welcome

        # Writing a row is a synchronous, DB-bound operation; it runs in a worker
        # thread, and the fan-out reaches this consumer through the channel layer.
        await sync_to_async(persist_observation)(
            "Madrid", temperature=Decimal("19.50"), humidity=52, wind_speed=Decimal("2.75")
        )

        message = await communicator.receive_json_from(timeout=10)
        await communicator.disconnect()
        return message

    message = async_to_sync(scenario)()

    assert message["event"] == "weather.update"
    assert message["payload"]["city"] == "Madrid"
    assert message["payload"]["temperature"] == 19.5
    assert message["payload"]["source"] == "live"


def test_ping_is_answered_pong(db):
    async def scenario():
        communicator = WebsocketCommunicator(application, "/ws/weather/", headers=ORIGIN)
        await communicator.connect()
        await communicator.receive_json_from(timeout=5)
        await communicator.send_json_to({"event": "ping"})
        message = await communicator.receive_json_from(timeout=5)
        await communicator.disconnect()
        return message

    assert async_to_sync(scenario)()["event"] == "pong"


def test_foreign_origin_is_rejected(db):
    async def scenario():
        communicator = WebsocketCommunicator(
            application, "/ws/weather/", headers=[(b"origin", b"http://evil.example")]
        )
        connected, _ = await communicator.connect()
        if connected:
            await communicator.disconnect()
        return connected

    # Cross-site WebSocket hijacking is the reason this validator exists; without
    # it any third-party page could subscribe to the live feed.
    assert async_to_sync(scenario)() is False
