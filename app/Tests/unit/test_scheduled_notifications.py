"""Unit tests for scheduled notification jobs; mock locks, DB and writes."""

from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4
from datetime import date, timedelta
import pytest

from src.jobs import tasks


@pytest.fixture
def reminder_context(monkeypatch):
    connection = object()
    lock = Mock(return_value=nullcontext(connection))
    upcoming = Mock(return_value=[])
    overdue = Mock(return_value=[])
    create = Mock(return_value=None)
    monkeypatch.setattr(tasks, "advisory_lock", lock)
    monkeypatch.setattr(tasks.taskData, "getUpcomingTasks", upcoming)
    monkeypatch.setattr(tasks.taskData, "getOverdueTasks", overdue)
    monkeypatch.setattr(tasks.notificationData, "createNotification", create)
    return connection, lock, upcoming, overdue, create


def task_row(assigned=True):
    return {
        "id": uuid4(),
        "title": "Unit test task",
        "assigned_to": uuid4() if assigned else None,
        "due_date": date.today() + timedelta(days=1)
    }


@pytest.mark.parametrize("job_name,fetch_index", [
    ("check_upcoming_deadlines", 2),
    ("check_overdue_tasks", 3),
])
def test_job_with_no_tasks_creates_no_notifications(reminder_context, job_name, fetch_index):
    connection, _, _, _, create = reminder_context
    result = getattr(tasks, job_name).run()
    reminder_context[fetch_index].assert_called_once_with(connection)
    create.assert_not_called()
    assert result["total_tasks"] == 0
    assert result["created"] == 0
    assert result["duplicates"] == 0
    assert result["unassigned"] == 0


@pytest.mark.parametrize("job_name,fetch_index,notification_type", [
    ("check_upcoming_deadlines", 2, "deadline"),
    ("check_overdue_tasks", 3, "overdue"),
])
def test_job_skips_unassigned_and_duplicate_tasks(
    reminder_context, job_name, fetch_index, notification_type
):
    connection, _, _, _, create = reminder_context
    new, duplicate, unassigned = task_row(), task_row(), task_row(False)
    reminder_context[fetch_index].return_value = [new, duplicate, unassigned]
    create.side_effect = [{"id": uuid4()}, None]

    result = getattr(tasks, job_name).run()

    assert result["total_tasks"] == 3
    assert result["created"] == 1
    assert result["duplicates"] == 1
    assert result["unassigned"] == 1
    assert create.call_count == 2
    for call, row in zip(create.call_args_list, [new, duplicate]):
        assert call.args[0] is connection
        assert call.args[1] == row["id"]
        assert call.args[2] == row["assigned_to"]
        assert call.args[3] == notification_type


@pytest.mark.parametrize("job_name", ["check_upcoming_deadlines", "check_overdue_tasks"])
def test_unavailable_distributed_lock_skips_work(reminder_context, job_name):
    _, lock, upcoming, overdue, create = reminder_context
    lock.return_value = nullcontext(None)
    getattr(tasks, job_name).run()
    lock.assert_called_once()
    upcoming.assert_not_called()
    overdue.assert_not_called()
    create.assert_not_called()
