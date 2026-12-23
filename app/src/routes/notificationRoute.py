from fastapi import APIRouter, Depends, Query
from uuid import UUID

from src.core.dependencies import get_current_user
from src.service import notificationService


router = APIRouter(
    prefix="/notifications",
    tags=["Notifications"]
)


@router.get("")
def getNotifications(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    unread_only: bool = False,
    current_user=Depends(get_current_user)
):

    return notificationService.getNotifications(
        current_user[0],
        page,
        limit,
        unread_only
    )


@router.get("/unread-count")
def getUnreadCount(
    current_user=Depends(get_current_user)
):

    return notificationService.getUnreadCount(
        current_user[0]
    )


@router.patch("/read-all")
def markAllNotificationsRead(
    current_user=Depends(get_current_user)
):

    return notificationService.markAllNotificationsRead(
        current_user[0]
    )


@router.patch("/{notification_id}/read")
def markNotificationRead(
    notification_id: UUID,
    current_user=Depends(get_current_user)
):

    return notificationService.markNotificationRead(
        notification_id,
        current_user[0]
    )