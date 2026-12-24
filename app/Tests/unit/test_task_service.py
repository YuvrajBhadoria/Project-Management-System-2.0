"""TaskFlow Phase 10.1: task service and business-rule unit tests.

Place in app/tests/unit/test_task_service.py.
Run from app: python -m pytest tests/unit/test_task_service.py -v

Data-layer writes, access checks and cache invalidation are mocked.
"""

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from src.service import taskService as service


@pytest.fixture
def ctx(monkeypatch):
    user_id, project_id, task_id = uuid4(), uuid4(), uuid4()
    task = {
        "id": task_id,
        "project_id": project_id,
        "created_by": user_id,
        "assigned_to": None,
        "title": "Sample task",
        "description": "Test",
        "status": "todo",
        "priority": "medium",
        "due_date": date.today() + timedelta(days=1),
        "team_id": None,
    }
    project = {
        "id": project_id, "organization_id": uuid4(), "team_id": None
    }
    access = Mock(return_value=(project, {"role": "member"}))
    monkeypatch.setattr(service, "checkProjectAccess", access)

    db = {}
    for name in (
        "createTask", "getTaskById", "getProjectTasks", "updateTask",
        "archiveTask", "updateTaskStatus", "bulkUpdateTasks",
    ):
        db[name] = Mock(return_value=dict(task))
        monkeypatch.setattr(service.taskData, name, db[name])

    db["getProjectTasks"].return_value = []
    cache = Mock(spec=["get", "set", "delete"])
    cache.get.return_value = None
    invalidate = Mock()
    monkeypatch.setattr(service, "invalidate_project_tasks", invalidate)

    # Version lookup may otherwise read or write project cache metadata.
    monkeypatch.setattr(
        service, "get_project_tasks_version", Mock(return_value="test-version"),
        raising=False,
    )
    return SimpleNamespace(
        user_id=user_id, project_id=project_id, task_id=task_id,
        task=task, project=project, db=db, cache=cache, access=access,
        invalidate=invalidate,
    )


def creation_input(due_date):
    return SimpleNamespace(
        title="New task", description="Test description", due_date=due_date,
        status="todo", priority="medium", assigned_to=None,
    )


def bulk_input(task_ids, fields):
    return SimpleNamespace(task_ids=task_ids, model_dump=Mock(return_value=fields))


def test_create_task_rejects_past_due_date(ctx):
    task = creation_input(date.today() - timedelta(days=1))
    with pytest.raises(HTTPException) as exc:
        service.createTask(ctx.project_id, task, ctx.user_id, ctx.cache)
    assert exc.value.status_code == 400
    ctx.db["createTask"].assert_not_called()
    ctx.invalidate.assert_not_called()


@pytest.mark.parametrize("due_date", [None, date.today()])
def test_create_task_accepts_optional_or_current_due_date(ctx, due_date):
    result = service.createTask(
        ctx.project_id, creation_input(due_date), ctx.user_id, ctx.cache
    )
    assert result == ctx.db["createTask"].return_value
    ctx.db["createTask"].assert_called_once()
    ctx.invalidate.assert_called_once()


def test_task_details_missing_returns_404(ctx):
    ctx.db["getTaskById"].return_value = None
    with pytest.raises(HTTPException) as exc:
        service.getTaskDetails(ctx.task_id, ctx.user_id, ctx.cache)
    assert exc.value.status_code == 404


def test_task_details_cache_miss_returns_database_result(ctx):
    result = service.getTaskDetails(ctx.task_id, ctx.user_id, ctx.cache)
    assert result == ctx.db["getTaskById"].return_value
    ctx.db["getTaskById"].assert_called_once()
    ctx.access.assert_called_once()


def test_update_task_rejects_past_due_date(ctx):
    updates = {"due_date": date.today() - timedelta(days=1)}
    with pytest.raises(HTTPException) as exc:
        service.updateTask(ctx.task_id, updates, ctx.user_id, ctx.cache)
    assert exc.value.status_code == 400
    ctx.db["updateTask"].assert_not_called()
    ctx.invalidate.assert_not_called()


def test_update_task_invalidates_project_task_list(ctx):
    result = service.updateTask(
        ctx.task_id, {"title": "Updated title"}, ctx.user_id, ctx.cache
    )
    assert result == ctx.db["updateTask"].return_value
    ctx.db["updateTask"].assert_called_once()
    ctx.invalidate.assert_called_once()
    assert ctx.invalidate.call_args.args[1] == ctx.project_id


def test_archive_task_invalidates_cache(ctx):
    result = service.archiveTask(ctx.task_id, ctx.user_id, ctx.cache)
    assert result == ctx.db["archiveTask"].return_value
    ctx.db["archiveTask"].assert_called_once()
    ctx.cache.delete.assert_called_once_with(f"task:{ctx.task_id}")
    ctx.invalidate.assert_called_once()


def test_completed_task_cannot_move_directly_to_todo(ctx):
    ctx.task["status"] = "completed"
    ctx.db["getTaskById"].return_value = dict(ctx.task)

    with pytest.raises(HTTPException) as exc:
        service.updateTaskStatus(ctx.task_id, "todo", ctx.user_id, ctx.cache)
    assert exc.value.status_code == 400
    ctx.db["updateTaskStatus"].assert_not_called()


@pytest.mark.parametrize(
    "case",
    ["empty_ids", "duplicate_ids", "empty_fields"],
)
def test_bulk_update_rejects_invalid_input(ctx, case):
    if case == "empty_ids":
        updates = bulk_input([], {"priority": "high"})
    elif case == "duplicate_ids":
        updates = bulk_input([ctx.task_id, ctx.task_id], {"priority": "high"})
    else:
        updates = bulk_input([ctx.task_id], {})

    with pytest.raises(HTTPException) as exc:
        service.bulkUpdateTasks(ctx.project_id, updates, ctx.user_id, ctx.cache)
    assert exc.value.status_code == 400
    ctx.db["bulkUpdateTasks"].assert_not_called()
    ctx.invalidate.assert_not_called()


def test_bulk_update_invalidates_each_task_and_project_once(ctx):
    task_ids = [ctx.task_id, uuid4(), uuid4()]
    updates = bulk_input(task_ids, {"priority": "high"})

    result = service.bulkUpdateTasks(
        ctx.project_id, updates, ctx.user_id, ctx.cache
    )

    assert result == ctx.db["bulkUpdateTasks"].return_value
    ctx.db["bulkUpdateTasks"].assert_called_once()
    expected_keys = {f"task:{task_id}" for task_id in task_ids}
    deleted_keys = {call.args[0] for call in ctx.cache.delete.call_args_list}
    assert deleted_keys == expected_keys
    assert ctx.cache.delete.call_count == len(task_ids)
    ctx.invalidate.assert_called_once()


def test_project_task_cache_key_distinguishes_filters_and_pagination(ctx):
    key = service.project_tasks_cache_key
    baseline = key(ctx.project_id, 1, 20, None, None, None)
    assert baseline == key(ctx.project_id, 1, 20, None, None, None)
    assert baseline != key(ctx.project_id, 2, 20, None, None, None)
    assert baseline != key(ctx.project_id, 1, 10, None, None, None)
    assert baseline != key(ctx.project_id, 1, 20, "bug", None, None)
    assert baseline != key(ctx.project_id, 1, 20, None, "todo", None)
    assert baseline != key(ctx.project_id, 1, 20, None, None, "high")
