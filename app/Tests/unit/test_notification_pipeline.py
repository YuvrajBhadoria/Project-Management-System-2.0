"""Unit tests for notification message dispatch and handling (no live broker)."""

import json
from contextlib import nullcontext
from unittest.mock import AsyncMock, MagicMock, Mock
from uuid import uuid4

import pytest

from src.jobs import notification_consumer as consumer
from src.jobs import outbox_publisher as publisher


@pytest.fixture
def event():
    return {
        "id": uuid4(), "event_type": "notification.created",
        "payload": {"user_id": str(uuid4()), "notification_id": str(uuid4())},
    }


def broker_message(body):
    message = MagicMock()
    message.body = body
    message.process.return_value.__aenter__.return_value = message
    message.process.return_value.__aexit__.return_value = False
    return message


def envelope(event):
    return {
        "event_id": str(event["id"]),
        "event_type": event["event_type"],
        "payload": event["payload"],
    }


@pytest.mark.asyncio
async def test_consumer_routes_notification_to_recipient(monkeypatch, event):
    send = AsyncMock()
    monkeypatch.setattr(consumer.manager, "send_personal_message", send)
    message = broker_message(json.dumps(envelope(event)).encode())

    await consumer.handle_notification(message)

    send.assert_awaited_once()
    args = send.await_args.args
    assert str(args[0]) == event["payload"]["user_id"]
    assert args[1]["event_id"] == str(event["id"])
    assert args[1]["notification_id"] == event["payload"]["notification_id"]
    assert args[1]["type"] == "notification.created"
    message.process.return_value.__aexit__.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["bad_json", "wrong_type", "bad_uuid", "missing_payload"])
async def test_consumer_ignores_unusable_events(monkeypatch, event, case):
    send = AsyncMock()
    monkeypatch.setattr(consumer.manager, "send_personal_message", send)
    data = envelope(event)
    if case == "wrong_type":
        data["event_type"] = "unrelated.event"
    elif case == "bad_uuid":
        data["payload"]["user_id"] = "not-a-uuid"
    elif case == "missing_payload":
        del data["payload"]
    body = b"not JSON" if case == "bad_json" else json.dumps(data).encode()
    await consumer.handle_notification(broker_message(body))
    send.assert_not_awaited()


def test_notification_event_uses_notification_publisher(monkeypatch, event):
    dispatch = Mock()
    monkeypatch.setattr(publisher, "publish_notification_event", dispatch)
    send_task = Mock()
    monkeypatch.setattr(publisher.celery_app, "send_task", send_task)
    publisher.publish_event(event)
    dispatch.assert_called_once_with(event)
    send_task.assert_not_called()


def test_unknown_event_type_is_rejected_before_broker_access(monkeypatch, event):
    connect = Mock()
    monkeypatch.setattr(publisher.celery_app, "connection_for_write", connect)
    event["event_type"] = "unknown.event"
    with pytest.raises(ValueError):
        publisher.publish_event(event)
    connect.assert_not_called()


@pytest.fixture
def fake_broker(monkeypatch):
    connection = Mock()
    connect = Mock(return_value=nullcontext(connection))
    producer = Mock()
    producer_factory = Mock(return_value=producer)
    send_task = Mock()
    monkeypatch.setattr(publisher.celery_app, "connection_for_write", connect)
    monkeypatch.setattr(publisher, "Producer", producer_factory)
    monkeypatch.setattr(publisher.celery_app, "send_task", send_task)
    return connection, producer, producer_factory, send_task


def test_notification_message_published_to_fanout(fake_broker, event):
    _, producer, _, send_task = fake_broker
    publisher.publish_notification_event(event)
    producer.publish.assert_called_once()
    call = producer.publish.call_args
    assert call.args[0] == envelope(event)
    exchange = call.kwargs["exchange"]
    assert exchange.name == "taskflow.notifications"
    assert exchange.type == "fanout"
    assert exchange.durable
    assert call.kwargs["routing_key"] == ""
    assert call.kwargs["retry"] is False
    assert call.kwargs["mandatory"] is False
    send_task.assert_not_called()


def test_notification_publication_failure_propagates(fake_broker, event):
    _, producer, _, _ = fake_broker
    producer.publish.side_effect = OSError("test broker unavailable")
    with pytest.raises(OSError):
        publisher.publish_notification_event(event)


def test_report_event_dispatches_celery_task(fake_broker, event):
    _, producer, _, send_task = fake_broker
    event["event_type"] = "report.requested"
    event["payload"] = {"report_id": str(uuid4())}
    publisher.publish_event(event)
    send_task.assert_called_once()
    call = send_task.call_args
    assert call.args[0] == "src.jobs.tasks.generate_project_report"
    assert call.kwargs["kwargs"] == event["payload"]
    assert call.kwargs["task_id"] == str(event["id"])
    assert call.kwargs["producer"] is producer
    assert call.kwargs["retry"] is False
    assert call.kwargs["mandatory"] is True
    assert call.kwargs["ignore_result"] is True
    producer.publish.assert_not_called()


def test_report_broker_return_is_treated_as_failure(fake_broker, event):
    _, _, factory, send_task = fake_broker
    event["event_type"] = "report.requested"
    event["payload"] = {"report_id": str(uuid4())}

    def return_unroutable(*args, **kwargs):
        callback = factory.call_args.kwargs["on_return"]
        callback(RuntimeError("unroutable"), "test", "test", b"")

    send_task.side_effect = return_unroutable
    with pytest.raises(RuntimeError):
        publisher.publish_event(event)
