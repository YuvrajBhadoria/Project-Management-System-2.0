import logging
from uuid import UUID
from fastapi import HTTPException
from datetime import date
import hashlib
import json
from src.core.cacheHelpers import safe_get,safe_set,safe_delete
from src.core.cacheKeys import get_project_tasks_version,invalidate_project_tasks
from src.data import activityData
from src.data import taskData
from src.data import projectData
from src.data import userData
from src.data import teamData
from src.data import organizationData
from src.core.cacheHelpers import cached_lookup
from src.jobs import jobHelpers

logger = logging.getLogger(__name__)

def checkProjectAccess(project_id, user_id, cache=None):

    project = cached_lookup(
        cache,
        f"project:{project_id}",
        lambda: projectData.getProjectById(project_id)
    )

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found"
        )

    project_member = cached_lookup(
        cache,
        f"project:{project_id}:member:{user_id}",
        lambda: projectData.getProjectMember(
            project_id, user_id
        )
    )

    org_id = project["organization_id"]

    org_member = cached_lookup(
        cache,
        f"org:{org_id}:member:{user_id}",
        lambda: organizationData.getOrganizationMember(
            org_id, user_id
        )
    )

    is_org_admin = (
        org_member is not None
        and org_member["role"] in ["owner", "admin"]
    )

    if project_member is None and not is_org_admin:
        raise HTTPException(
            status_code=403,
            detail="You are not authorized to access this project"
        )

    return project, org_member

def createTask(project_id, task, current_user_id  , cache):

    project, org_member = checkProjectAccess(project_id, current_user_id)

    if task.due_date is not None and task.due_date < date.today():
        raise HTTPException(status_code=400, detail="Due date cannot be in the past")

    result = taskData.createTask(
        project_id=project_id,
        team_id=project["team_id"],
        title=task.title,
        description=task.description,
        due_date=task.due_date,
        created_by=current_user_id,
    )

    invalidate_project_tasks(cache,
                             project_id)

    return result


def project_tasks_cache_key(
    project_id,
    page,
    limit,
    search,
    status,
    priority
):
    params = {
        "page": page,
        "limit": limit,
        "search": search,
        "status": status,
        "priority": priority
    }

    serialized = json.dumps(params, sort_keys=True)

    param_hash = hashlib.sha256(
        serialized.encode()
    ).hexdigest()

    return f"project:{project_id}:tasks:{param_hash}"



def getProjectTasks(project_id, current_user_id, page, limit, search, status, priority, cache):

    checkProjectAccess(project_id, current_user_id,cache)
    
    version = get_project_tasks_version(cache, project_id)
    
    if version is not None:
        key = project_tasks_cache_key(
            project_id,
            page,
            limit,
            search,
            status,
            priority
        )
        key = f"{key}:version:{version}"
        
        tasks = safe_get(key, cache)

        if tasks is not None:
            return tasks

    tasks = taskData.getProjectTasks(
        project_id=project_id,
        page=page,
        limit=limit,
        search=search,
        status=status,
        priority=priority
    )

    if tasks is None:
        raise HTTPException(status_code=404, detail="No tasks found")
    
    if version is not None:
        safe_set(key, tasks, cache, ttl_ms=15000)

    return tasks


def getTaskDetails(task_id, current_user_id, cache):

    key = f"task:{task_id}"

    task = safe_get(key, cache)

    if task is not None:

        checkProjectAccess(
            UUID(str(task["project_id"])),
            current_user_id,
            cache
        )

        return task

    task = taskData.getTaskById(task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found"
        )

    checkProjectAccess(
        task["project_id"],
        current_user_id,
        cache
    )

    safe_set(key, task, cache, ttl_ms=30000)

    return task


def updateTask(task_id, updates, current_user_id,cache):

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

    result =  taskData.updateTask(
        task_id, updates, actor_id=current_user_id, existing_task=task
    )

    safe_delete(f"task:{task_id}", cache)
    invalidate_project_tasks(cache,
                             task["project_id"])

    
    return result


def archiveTask(task_id, current_user_id,cache):

    task = taskData.getTaskById(task_id)

    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    project, org_member = checkProjectAccess(task["project_id"], current_user_id)

    is_admin = org_member is not None and org_member["role"] in ["owner", "admin"]

    if task["created_by"] != current_user_id and not is_admin:
        raise HTTPException(
            status_code=403, detail="You don't have permission to archive this task"
        )

    result = taskData.archiveTask(task_id, actor_id=current_user_id)
    safe_delete(f"task:{task_id}", cache)
    invalidate_project_tasks(cache, task["project_id"])
    return result


def assignTask(task_id, username, current_user_id, cache):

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

    result = taskData.assignTask(
        task_id,
        user_id,
        actor_id=current_user_id,
        old_assignee_id=task.get("assigned_to"),
    )
   
    if user_id is not None:
        # Send notification asynchronously using Celery
        jobHelpers.safe_send_task_assignment_notification(str(task_id), str(user_id))
    
    safe_delete(f"task:{task_id}", cache)
    
    invalidate_project_tasks(cache,
                             task["project_id"])

    return result

def updateTaskStatus(task_id, status, current_user_id,cache):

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

    result = taskData.updateTaskStatus(
        task_id, status, actor_id=current_user_id, old_status=task["status"]
    )
    safe_delete(f"task:{task_id}", cache)
    
    invalidate_project_tasks(cache,
                            task["project_id"])

    return result


def bulkUpdateTasks(project_id, updates, current_user_id, cache):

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

    result = taskData.bulkUpdateTasks(
        project_id, updates.task_ids, update_fields, actor_id=current_user_id
    )
    for task_id in updates.task_ids:
        safe_delete(f"task:{task_id}", cache)
    
    invalidate_project_tasks(cache, project_id)
    return result


def getTaskActivity(task_id, current_user_id, limit=50, offset=0):

    task = taskData.getTaskById(task_id)

    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    checkProjectAccess(task["project_id"], current_user_id)

    return activityData.getTaskActivityLogs(task_id=task_id, limit=limit, offset=offset)
