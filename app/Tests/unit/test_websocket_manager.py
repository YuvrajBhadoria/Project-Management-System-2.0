"""TaskFlow Phase 10.1: WebSocket connection manager unit tests.

Place in app/tests/unit/test_websocket_manager.py.
Run from app: python -m pytest tests/unit/test_websocket_manager.py -v

Uses fake WebSockets; no running HTTP server or RabbitMQ required.
"""

import asyncio
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import WebSocketDisconnect

from src.core.websocketManager import ConnectionManager


def make_socket():
    ws = Mock(spec=["accept", "send_json", "close"])
    ws.accept = AsyncMock()
    ws.send_json = AsyncMock()
    ws.close = AsyncMock()
    return ws


@pytest.fixture
def manager():
    return ConnectionManager()


@pytest.mark.asyncio
async def test_connect_accepts_and_registers_socket(manager):
    user = uuid4()
    ws = make_socket()
    await manager.connect(user, ws)

    ws.accept.assert_awaited_once()
    assert manager.is_online(user)
    assert manager.get_connection_count() == 1
    assert ws in manager.active_connection[user]


@pytest.mark.asyncio
async def test_multiple_devices_are_registered_for_same_user(manager):
    user = uuid4()
    first, second = make_socket(), make_socket()
    await manager.connect(user, first)
    await manager.connect(user, second)

    assert manager.get_connection_count() == 2
    assert manager.active_connection[user] == {first, second}


@pytest.mark.asyncio
async def test_failed_accept_does_not_register_connection(manager):
    user = uuid4()
    ws = make_socket()
    ws.accept.side_effect = RuntimeError("accept failed")
    with pytest.raises(RuntimeError):
        await manager.connect(user, ws)

    assert not manager.is_online(user)
    assert manager.get_connection_count() == 0


@pytest.mark.asyncio
async def test_disconnecting_one_device_preserves_other_devices(manager):
    user = uuid4()
    first, second = make_socket(), make_socket()
    await manager.connect(user, first)
    await manager.connect(user, second)

    manager.disconnect(user, first)

    assert manager.is_online(user)
    assert manager.active_connection[user] == {second}
    assert manager.get_connection_count() == 1


@pytest.mark.asyncio
async def test_last_disconnect_removes_user_and_is_idempotent(manager):
    user = uuid4()
    ws = make_socket()
    await manager.connect(user, ws)
    manager.disconnect(user, ws)
    manager.disconnect(user, ws)

    assert not manager.is_online(user)
    assert user not in manager.active_connection
    assert manager.get_connection_count() == 0


@pytest.mark.asyncio
async def test_online_status_is_false_for_unknown_user(manager):
    assert not manager.is_online(uuid4())


@pytest.mark.asyncio
async def test_offline_message_is_noop(manager):
    await manager.send_personal_message(uuid4(), {"type": "notification.created"})
    assert manager.get_connection_count() == 0


@pytest.mark.asyncio
async def test_message_delivers_to_all_devices_of_intended_user(manager):
    user = uuid4()
    message = {"type": "notification.created", "event_id": str(uuid4())}
    first, second = make_socket(), make_socket()
    await manager.connect(user, first)
    await manager.connect(user, second)

    await manager.send_personal_message(user, message)

    first.send_json.assert_awaited_once_with(message)
    second.send_json.assert_awaited_once_with(message)
    assert manager.get_connection_count() == 2


@pytest.mark.asyncio
async def test_message_never_delivers_to_other_users(manager):
    recipient, other_user = uuid4(), uuid4()
    first, other = make_socket(), make_socket()
    await manager.connect(recipient, first)
    await manager.connect(other_user, other)
    message = {"type": "notification.created"}

    await manager.send_personal_message(recipient, message)

    first.send_json.assert_awaited_once_with(message)
    other.send_json.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("timeout"),
        OSError("connection reset"),
        RuntimeError("connection closed"),
        WebSocketDisconnect(code=1006),
    ],
)
async def test_failed_socket_is_removed_but_healthy_socket_receives(manager, error):
    user = uuid4()
    bad, good = make_socket(), make_socket()
    bad.send_json.side_effect = error
    await manager.connect(user, bad)
    await manager.connect(user, good)
    message = {"event_id": "test"}

    await manager.send_personal_message(user, message)

    good.send_json.assert_awaited_once_with(message)
    bad.close.assert_awaited_once()
    assert manager.active_connection[user] == {good}
    assert manager.get_connection_count() == 1


@pytest.mark.asyncio
async def test_close_failure_does_not_prevent_connection_cleanup(manager):
    user = uuid4()
    ws = make_socket()
    ws.send_json.side_effect = TimeoutError("send timed out")
    ws.close.side_effect = RuntimeError("already closed")
    await manager.connect(user, ws)

    await manager.send_personal_message(user, {"event_id": "test"})

    assert not manager.is_online(user)
    assert manager.get_connection_count() == 0


@pytest.mark.asyncio
async def test_independent_sends_start_concurrently(manager):
    user = uuid4()
    first, second = make_socket(), make_socket()
    started_first = asyncio.Event()
    started_second = asyncio.Event()
    release = asyncio.Event()

    async def send_first(message):
        started_first.set()
        await release.wait()

    async def send_second(message):
        started_second.set()
        await release.wait()

    first.send_json.side_effect = send_first
    second.send_json.side_effect = send_second
    await manager.connect(user, first)
    await manager.connect(user, second)

    publishing = asyncio.create_task(
        manager.send_personal_message(user, {"event_id": "test"})
    )
    try:
        # Both operations must start before either is allowed to finish.
        # Sequential sends cannot pass this barrier.
        await asyncio.wait_for(
            asyncio.gather(started_first.wait(), started_second.wait()),
            timeout=1.0,
        )
    finally:
        release.set()
        await asyncio.wait_for(publishing, timeout=5.0)

    assert manager.get_connection_count() == 2


@pytest.mark.asyncio
async def test_stalled_send_really_times_out(manager):
    user = uuid4()
    ws = make_socket()
    never = asyncio.Event()

    async def stalled(message):
        await never.wait()

    ws.send_json.side_effect = stalled
    await manager.connect(user, ws)

    # The real manager uses a two-second send timeout.
    await asyncio.wait_for(
        manager.send_personal_message(user, {"event_id": "test"}),
        timeout=5.0,
    )

    ws.close.assert_awaited_once()
    assert not manager.is_online(user)
    assert manager.get_connection_count() == 0
