from fastapi import APIRouter, Depends
from uuid import UUID
from src.models.Comment import CreateComment, UpdateComment
from src.service import commentService
from src.core.dependencies import get_current_user

router = APIRouter()


# POST /tasks/{task_id}/comments
@router.post("/tasks/{task_id}/comments")
def createComment(
    task_id: UUID,
    comment: CreateComment,
    current_user=Depends(get_current_user)
):
    return commentService.createComment(
        task_id,
        comment,
        current_user[0]
    )


# GET /tasks/{task_id}/comments?page=1&limit=20
@router.get("/tasks/{task_id}/comments")
def getTaskComments(
    task_id: UUID,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    current_user=Depends(get_current_user)
):
    return commentService.getTaskComments(
        task_id,
        current_user[0],
        page,
        limit
    )

# PATCH /comments/{comment_id}
@router.patch("/comments/{comment_id}")
def updateComment(
    comment_id: UUID,
    comment: UpdateComment,
    current_user=Depends(get_current_user)
):
    return commentService.updateComment(
        comment_id,
        comment,
        current_user[0]
    )


# DELETE /comments/{comment_id}
@router.delete("/comments/{comment_id}")
def deleteComment(
    comment_id: UUID,
    current_user=Depends(get_current_user)
):
    return commentService.deleteComment(
        comment_id,
        current_user[0]
    )