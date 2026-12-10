import logging

from fastapi import HTTPException
from datetime import date

from src.data import activityData
from src.data import taskData
from src.data import projectData
from src.data import userData
from src.data import teamData
from src.data import organizationData

logger = logging.getLogger(__name__)


def checkProjectAccess(project_id, user_id):

    project = projectData.getProjectById(project_id)

    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    # Check project membership
    project_member = projectData.getProjectMember(project_id, user_id)

    # Check organization role
    org_member = organizationData.getOrganizationMember(
        project["organization_id"], user_id
    )

    # Organization owner/admin can access all projects
    is_org_admin = org_member is not None and org_member["role"] in ["owner", "admin"]

    if project_member is None and not is_org_admin:
        raise HTTPException(
            status_code=403, detail="You are not authorized to access this project"
        )

    return project, org_member


def createTask(project_id, task, current_user_id):

    project, org_member = checkProjectAccess(project_id, current_user_id)

    if task.due_date is not None and task.due_date < date.today():
        raise HTTPException(status_code=400, detail="Due date cannot be in the past")

    return taskData.createTask(
        project_id=project_id,
        team_id=project["team_id"],
        title=task.title,
        description=task.description,
        due_date=task.due_date,
        created_by=current_user_id,
    )


def getProjectTasks(project_id, current_user_id, status=None, priority=None):

    checkProjectAccess(project_id, current_user_id)

    return taskData.getProjectTasks(project_id, status, priority)


def getTaskDetails(task_id, current_user_id):

    task = taskData.getTaskById(task_id)

    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    checkProjectAccess(task["project_id"], current_user_id)

    return task


def updateTask(task_id, updates, current_user_id):

    task = taskData.getTaskById(task_id)

    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    project, org_member = checkProjectAccess(task["project_id"], current_user_id)

    # Only creator or organization owner/admin can update
    is_admin = org_member is not None and org_member["role"] in ["owner", "admin"]

    if task["created_by"] != current_user_id and not is_admin:
        raise HTTPException(
            status_code=403, detail="You don't have permission to update this task"
        )

    if (
        "due_date" in updates
        and updates["due_date"] is not None
        and updates["due_date"] < date.today()
    ):
        raise HTTPException(status_code=400, detail="Due date cannot be in the past")

    return taskData.updateTask(
        task_id, updates, actor_id=current_user_id, existing_task=task
    )


def archiveTask(task_id, current_user_id):

    task = taskData.getTaskById(task_id)

    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    project, org_member = checkProjectAccess(task["project_id"], current_user_id)

    is_admin = org_member is not None and org_member["role"] in ["owner", "admin"]

    if task["created_by"] != current_user_id and not is_admin:
        raise HTTPException(
            status_code=403, detail="You don't have permission to archive this task"
        )

    return taskData.archiveTask(task_id, actor_id=current_user_id)


def assignTask(task_id, username, current_user_id):

    task = taskData.getTaskById(task_id)

    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    project, org_member = checkProjectAccess(task["project_id"], current_user_id)

    is_admin = org_member is not None and org_member["role"] in ["owner", "admin"]

    if task["created_by"] != current_user_id and not is_admin:
        raise HTTPException(
            status_code=403, detail="You don't have permission to assign this task"
        )

    # Support unassigning if username is None
    if username is None:
        user_id = None
    else:
        user = userData.getUserByUsername(username)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")
        user_id = user[0]

        # Check whether assigned user belongs to the same organization
        target_member = organizationData.getOrganizationMember(
            project["organization_id"], user_id
        )

        if target_member is None:
            raise HTTPException(
                status_code=400, detail="Assigned user must belong to this organization"
            )

    return taskData.assignTask(
        task_id,
        user_id,
        actor_id=current_user_id,
        old_assignee_id=task.get("assigned_to"),
    )


def updateTaskStatus(task_id, status, current_user_id):

    task = taskData.getTaskById(task_id)

    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    project, org_member = checkProjectAccess(task["project_id"], current_user_id)

    is_admin = org_member is not None and org_member["role"] in ["owner", "admin"]

    if task["created_by"] != current_user_id and not is_admin:
        raise HTTPException(
            status_code=403,
            detail="You don't have permission to change this task's status",
        )

    if task["status"] == "completed" and status == "todo":
        raise HTTPException(
            status_code=400,
            detail="Completed tasks must be explicitly reopened before moving to TODO",
        )

    return taskData.updateTaskStatus(
        task_id, status, actor_id=current_user_id, old_status=task["status"]
    )


def bulkUpdateTasks(project_id, updates, current_user_id):

    project, org_member = checkProjectAccess(project_id, current_user_id)

    if not updates.task_ids:
        raise HTTPException(status_code=400, detail="No task IDs provided")

    if len(set(updates.task_ids)) != len(updates.task_ids):
        raise HTTPException(
            status_code=400, detail="Duplicate task IDs are not allowed"
        )

    update_fields = updates.model_dump(exclude={"task_ids"}, exclude_unset=True)

    if not update_fields:
        raise HTTPException(status_code=400, detail="No fields provided for update")

    return taskData.bulkUpdateTasks(
        project_id, updates.task_ids, update_fields, actor_id=current_user_id
    )


def getTaskActivity(task_id, current_user_id, limit=50, offset=0):

    task = taskData.getTaskById(task_id)

    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    checkProjectAccess(task["project_id"], current_user_id)

    return activityData.getTaskActivityLogs(task_id=task_id, limit=limit, offset=offset)
