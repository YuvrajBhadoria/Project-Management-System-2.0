from fastapi import HTTPException
from src.data import notificationData


def getNotifications(current_user_id, page, limit, unread_only=False):

    offset = (page - 1) * limit

    return notificationData.getNotifications(
        user_id=current_user_id,
        limit=limit,
        offset=offset,
        unread_only=unread_only
    )


def getUnreadCount(current_user_id):

    count = notificationData.getUnreadCount(current_user_id)

    return {
        "unread_count": count
    }


def markNotificationRead(notification_id, current_user_id):

    notification = notificationData.markNotificationRead(
        notification_id,
        current_user_id
    )

    if notification is None:
        raise HTTPException(
            status_code=404,
            detail="Notification not found"
        )

    return notification


def markAllNotificationsRead(current_user_id):

    updated_count = notificationData.markAllNotificationsRead(
        current_user_id
    )

    return {
        "message": "All notifications marked as read",
        "updated_count": updated_count
    }