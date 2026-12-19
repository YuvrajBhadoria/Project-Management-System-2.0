from fastapi import APIRouter, Depends, Query
from uuid import UUID
from src.models.Tasks import (
    TaskCreate,
    TaskUpdate,
    TaskAssign,
    TaskStatusUpdate,
    BulkTaskUpdate,
)
from src.service import taskService
from src.core.dependencies import get_current_user
from src.core.dependencies import get_cache

router = APIRouter()


# POST /projects/{project_id}/tasks
@router.post("/projects/{project_id}/tasks")
def createTask(
    project_id: UUID, task: TaskCreate, current_user=Depends(get_current_user), cache=Depends(get_cache)
):
    return taskService.createTask(project_id, task, current_user[0], cache)


# GET /projects/{project_id}/tasks
@router.get("/projects/{project_id}/tasks")
def getProjectTasks(
    project_id: UUID,
    status: str | None = None,
    priority: str | None = None,
    search: str | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    current_user=Depends(get_current_user),
    cache=Depends(get_cache)
):

    return taskService.getProjectTasks(
        project_id,
        current_user[0],
        page,
        limit,
        search,
        status,
        priority,
        cache
    )


# GET /tasks/{task_id}
@router.get("/tasks/{task_id}")
def getTaskDetails(task_id: UUID,
                   current_user=Depends(get_current_user),
                   cache=Depends(get_cache)):
    return taskService.getTaskDetails(task_id, current_user[0], cache)


# PATCH /tasks/{task_id}
@router.patch("/tasks/{task_id}")
def updateTask(
    task_id: UUID, updates: TaskUpdate,
    current_user=Depends(get_current_user),
    cache=Depends(get_cache)
):
    task_updates = updates.model_dump(exclude_unset=True)

    return taskService.updateTask(task_id, task_updates, current_user[0],cache)


# DELETE /tasks/{task_id}
@router.delete("/tasks/{task_id}")
def archiveTask(task_id: UUID, current_user=Depends(get_current_user), cache=Depends(get_cache)):
    return taskService.archiveTask(task_id, current_user[0],cache)


# PATCH /tasks/{task_id}/assign
@router.patch("/tasks/{task_id}/assign")
def assignTask(
    task_id: UUID, assignment: TaskAssign, current_user=Depends(get_current_user), cache=Depends(get_cache)
):
    return taskService.assignTask(task_id, assignment.username, current_user[0], cache)


# PATCH /tasks/{task_id}/status
@router.patch("/tasks/{task_id}/status")
def updateTaskStatus(
    task_id: UUID,
    status_update: TaskStatusUpdate,
    current_user=Depends(get_current_user),
    cache=Depends(get_cache)
):
    return taskService.updateTaskStatus(task_id, status_update.status, current_user[0], cache)


@router.patch("/projects/{project_id}/tasks/bulk")
def bulkUpdateTasks(
    project_id: UUID, updates: BulkTaskUpdate, current_user=Depends(get_current_user), cache=Depends(get_cache)
):
    return taskService.bulkUpdateTasks(project_id, updates, current_user[0], cache)
