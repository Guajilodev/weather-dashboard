"""WebSocket tests against the real ASGI application.

The consumer is exercised through `config.asgi.application`, so the Origin
validation, the routing table and the channel layer configuration are all part of
what is being tested -- not just the consumer class in isolation.
"""

from __future__ import annotations

from decimal import Decimal

from asgiref.sync import async_to_sync, sync_to_async
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from redis.asyncio.connection import DEFAULT_SOCKET_TIMEOUT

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


def test_channel_layer_socket_timeout_outlives_the_blocking_read():
    """redis-py 8 defaults `socket_timeout` to 5s and channels_redis blocks for 5s.

    When the two deadlines tie, the blocking read loses the race and raises
    `redis.exceptions.TimeoutError`, which the layer does not catch, so daphne
    closes every idle WebSocket with 1011. Measured before the fix: 1008 such
    errors in 60 minutes and no socket surviving a full minute, which also
    silently demoted the live feed to REST polling. The layer must therefore set
    a socket timeout strictly above the blocking read.
    """
    layer = get_channel_layer()
    blocking_timeout = layer.brpop_timeout
    socket_timeout = layer.hosts[0].get("socket_timeout")

    assert blocking_timeout > 0
    assert socket_timeout is not None, (
        "the channel layer must set socket_timeout explicitly: redis-py's default "
        f"({DEFAULT_SOCKET_TIMEOUT}s) equals channels_redis's blocking timeout"
    )
    assert socket_timeout > blocking_timeout
