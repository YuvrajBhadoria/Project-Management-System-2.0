"""Unit tests for session-expiry cleanup, without starting the ASGI lifespan."""

import asyncio
import importlib
import time
from unittest.mock import AsyncMock, Mock
from uuid import uuid4
import sys
import pytest
from fastapi import WebSocketDisconnect

from src.core.websocketManager import ConnectionManager

@pytest.fixture
def route_context(monkeypatch):

    from src.main import app

    endpoints = []

    for name, module in list(sys.modules.items()):

        if module is None or not name.startswith("src."):
            continue

        endpoint = getattr(
            module,
            "notification_socket",
            None
        )

        if (
            callable(endpoint)
            and getattr(endpoint, "__module__", None) == name
        ):
            endpoints.append((module, endpoint))

    assert len(endpoints) == 1, (
        "Could not uniquely locate notification_socket"
    )

    module, endpoint = endpoints[0]

    manager = ConnectionManager()

    monkeypatch.setattr(module, "manager", manager)

    ws = Mock(
        spec=["accept", "send_json", "receive_text", "close"]
    )

    ws.accept = AsyncMock()
    ws.send_json = AsyncMock()
    ws.receive_text = AsyncMock()
    ws.close = AsyncMock()

    return endpoint, manager, ws


@pytest.mark.asyncio
async def test_expired_session_is_never_registered(route_context):
    endpoint, manager, ws = route_context
    user_id = uuid4()
    await endpoint(ws, ((user_id,), time.time() - 1))
    ws.accept.assert_not_awaited()
    ws.close.assert_awaited_once()
    assert ws.close.await_args.kwargs["code"] == 1008
    assert not manager.is_online(user_id)


@pytest.mark.asyncio
async def test_valid_session_disconnects_cleanly(route_context):
    endpoint, manager, ws = route_context
    user_id = uuid4()
    ws.receive_text.side_effect = WebSocketDisconnect(code=1000)
    await endpoint(ws, ((user_id,), time.time() + 10))
    ws.accept.assert_awaited_once()
    ws.send_json.assert_awaited_once_with({"type": "connection_established"})
    assert not manager.is_online(user_id)


@pytest.mark.asyncio
async def test_session_expires_while_waiting_for_message(route_context):
    endpoint, manager, ws = route_context
    user_id = uuid4()
    never = asyncio.Event()

    async def wait_forever():
        await never.wait()

    ws.receive_text.side_effect = wait_forever
    await asyncio.wait_for(
        endpoint(ws, ((user_id,), time.time() + 0.1)),
        timeout=2,
    )
    ws.accept.assert_awaited_once()
    ws.close.assert_awaited_once()
    assert ws.close.await_args.kwargs["code"] == 1008
    assert ws.close.await_args.kwargs["reason"] == "Session expired"
    assert not manager.is_online(user_id)
    assert manager.get_connection_count() == 0
