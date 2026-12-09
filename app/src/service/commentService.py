from fastapi import HTTPException
from src.data import commentData
from src.data import taskData
from src.service import taskService


def createComment(task_id, comment, current_user_id):
    task = taskData.getTaskById(task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found"
        )

    taskService.checkProjectAccess(task["project_id"], current_user_id)

    clean_content = comment.content.strip()
    if not clean_content:
        raise HTTPException(
            status_code=400,
            detail="Comment cannot be empty"
        )

    return commentData.createComment(
        task_id=task_id,
        user_id=current_user_id,
        content=clean_content
    )


def getTaskComments(task_id, current_user_id, page=1, limit=20):
    task = taskData.getTaskById(task_id)

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found"
        )

    taskService.checkProjectAccess(task["project_id"], current_user_id)

    offset = (page - 1) * limit
    result = commentData.getTaskComments(task_id, limit, offset)

    return {
        "page": page,
        "limit": limit,
        "total": result["total"],
        "comments": result["comments"]
    }

def updateComment(comment_id, comment, current_user_id):
    existing_comment = commentData.getCommentById(comment_id)

    if existing_comment is None:
        raise HTTPException(
            status_code=404,
            detail="Comment not found"
        )

    task = taskData.getTaskById(existing_comment["task_id"])

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found"
        )

    taskService.checkProjectAccess(task["project_id"], current_user_id)

    # Only the comment author can edit their comment
    if existing_comment["user_id"] != current_user_id:
        raise HTTPException(
            status_code=403,
            detail="You don't have permission to edit this comment"
        )

    clean_content = comment.content.strip()
    if not clean_content:
        raise HTTPException(
            status_code=400,
            detail="Comment cannot be empty"
        )

    return commentData.updateComment(comment_id, clean_content)


def deleteComment(comment_id, current_user_id):
    existing_comment = commentData.getCommentById(comment_id)

    if existing_comment is None:
        raise HTTPException(
            status_code=404,
            detail="Comment not found"
        )

    task = taskData.getTaskById(existing_comment["task_id"])

    if task is None:
        raise HTTPException(
            status_code=404,
            detail="Task not found"
        )

    project, org_member = taskService.checkProjectAccess(
        task["project_id"],
        current_user_id
    )

    is_admin = (
        org_member is not None
        and org_member["role"] in ["owner", "admin"]
    )

    # Only the comment author or an organization owner/admin can delete
    if existing_comment["user_id"] != current_user_id and not is_admin:
        raise HTTPException(
            status_code=403,
            detail="You don't have permission to delete this comment"
        )

    commentData.deleteComment(comment_id)

    return {"message": "Comment deleted successfully"}