"""TaskFlow Phase 10.1: authorization and access-control unit tests.

Place in app/tests/unit/test_authorization.py.
Run from app: python -m pytest tests/unit/test_authorization.py -v

All data-access and cache operations exercised by these tests are mocked.
"""

from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from src.service import taskService as service


@pytest.fixture
def access_context(monkeypatch):
    user_id = uuid4()
    project_id = uuid4()
    organization_id = uuid4()
    project = {
        "id": project_id,
        "organization_id": organization_id,
        "team_id": uuid4(),
    }
    get_project = Mock(return_value=project)
    get_project_member = Mock(return_value=None)
    get_org_member = Mock(return_value=None)
    monkeypatch.setattr(service.projectData, "getProjectById", get_project)
    monkeypatch.setattr(service.projectData, "getProjectMember", get_project_member)
    monkeypatch.setattr(service.organizationData, "getOrganizationMember", get_org_member)

    return SimpleNamespace(
        user_id=user_id, project_id=project_id,
        organization_id=organization_id, project=project,
        get_project=get_project, get_project_member=get_project_member,
        get_org_member=get_org_member,
    )


def test_missing_project_returns_404(access_context):
    c = access_context
    c.get_project.return_value = None

    with pytest.raises(HTTPException) as exc:
        service.checkProjectAccess(c.project_id, c.user_id)

    assert exc.value.status_code == 404
    c.get_project_member.assert_not_called()
    c.get_org_member.assert_not_called()


def test_project_member_can_access_project(access_context):
    c = access_context
    c.get_project_member.return_value = {
        "project_id": c.project_id, "user_id": c.user_id, "role": "member"
    }
    project, _ = service.checkProjectAccess(c.project_id, c.user_id)
    assert project["id"] == c.project_id
    c.get_project_member.assert_called_once_with(c.project_id, c.user_id)


@pytest.mark.parametrize("role", ["owner", "admin"])
def test_organization_privileged_member_can_access_project(access_context, role):
    c = access_context
    c.get_org_member.return_value = {
        "organization_id": c.organization_id, "user_id": c.user_id, "role": role
    }
    project, org_member = service.checkProjectAccess(c.project_id, c.user_id)
    assert project["id"] == c.project_id
    assert org_member["role"] == role
    c.get_org_member.assert_called_once_with(c.organization_id, c.user_id)


def test_regular_organization_member_without_project_membership_is_denied(access_context):
    c = access_context
    c.get_org_member.return_value = {
        "organization_id": c.organization_id, "user_id": c.user_id, "role": "member"
    }
    with pytest.raises(HTTPException) as exc:
        service.checkProjectAccess(c.project_id, c.user_id)
    assert exc.value.status_code == 403


def test_user_without_membership_is_denied(access_context):
    c = access_context
    with pytest.raises(HTTPException) as exc:
        service.checkProjectAccess(c.project_id, c.user_id)
    assert exc.value.status_code == 403


@pytest.fixture
def mutation_context(monkeypatch):
    task_id = uuid4()
    user_id = uuid4()
    project_id = uuid4()
    task = {
        "id": task_id, "project_id": project_id, "created_by": uuid4(),
        "assigned_to": None, "status": "todo", "title": "Test",
        "description": None, "due_date": None,
    }
    monkeypatch.setattr(service.taskData, "getTaskById", Mock(return_value=task))
    access = Mock(return_value=(
        {"id": project_id, "organization_id": uuid4(), "team_id": None},
        {"role": "member"},
    ))
    monkeypatch.setattr(service, "checkProjectAccess", access)

    # If an unauthorized mutation unexpectedly reaches the data layer,
    # the test still cannot modify an actual task record.
    writes = {}
    for name in ("updateTask", "archiveTask", "assignTask", "updateTaskStatus"):
        writes[name] = Mock(return_value=dict(task))
        monkeypatch.setattr(service.taskData, name, writes[name])

    cache = Mock(spec=["get", "set", "delete"])
    cache.get.return_value = None
    monkeypatch.setattr(service, "invalidate_project_tasks", Mock())

    return SimpleNamespace(
        task_id=task_id, user_id=user_id, task=task,
        access=access, writes=writes, cache=cache,
    )


@pytest.mark.parametrize(
    "operation,args",
    [
        ("updateTask", ({"title": "Unauthorized edit"},)),
        ("archiveTask", ()),
        ("assignTask", (None,)),
        ("updateTaskStatus", ("in_progress",)),
    ],
)
def test_regular_noncreator_cannot_modify_task(mutation_context, operation, args):
    c = mutation_context

    with pytest.raises(HTTPException) as exc:
        getattr(service, operation)(c.task_id, *args, c.user_id, c.cache)

    assert exc.value.status_code == 403
    c.access.assert_called_once()
    c.writes[operation].assert_not_called()
    c.cache.set.assert_not_called()
    c.cache.delete.assert_not_called()


@pytest.mark.parametrize("role", ["owner", "admin"])
def test_organization_admin_can_update_others_task(mutation_context, role):
    c = mutation_context
    project, _ = c.access.return_value
    c.access.return_value = (project, {"role": role})

    updated = service.updateTask(
        c.task_id, {"title": "Allowed edit"}, c.user_id, c.cache
    )

    c.writes["updateTask"].assert_called_once()
    assert updated == c.writes["updateTask"].return_value
