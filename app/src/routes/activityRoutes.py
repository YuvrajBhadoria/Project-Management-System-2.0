from uuid import UUID
from fastapi import Depends, Query, APIRouter

from src.core.dependencies import get_current_user
from src.service import taskService

router = APIRouter()


@router.get("/tasks/{task_id}/activity")
def getTaskActivity(
    task_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user=Depends(get_current_user),
):
    return taskService.getTaskActivity(
        task_id=task_id,
        current_user_id=current_user[0],
        limit=limit,
        offset=offset,
    )
