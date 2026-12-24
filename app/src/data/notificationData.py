from psycopg.rows import dict_row
from src.data.database import pool
from src.data import outboxData

def createNotification(conn, task_id, user_id, notification_type, message):
    query = """
        INSERT INTO notifications (
            task_id,
            user_id,
            notification_type,
            message
        )
        VALUES (%s, %s, %s, %s)

        ON CONFLICT (
            task_id,
            user_id,
            notification_type,
            notification_date
        )
        DO NOTHING

        RETURNING *;
    """

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, (task_id, user_id, notification_type, message))
        notification = cur.fetchone()

        if notification is not None:

            outboxData.createEvent(
                conn,
                event_type="notification.created",
                payload={
                    "notification_id": str(notification["id"]),
                    "user_id": str(notification["user_id"]),
                },
            )

        return notification


def getNotifications(user_id, limit=20, offset=0, unread_only=False):

    query = """
        SELECT *
        FROM notifications
        WHERE user_id = %s
          AND (%s = FALSE OR is_read = FALSE)
        ORDER BY created_at DESC, id DESC
        LIMIT %s OFFSET %s;
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, (user_id, unread_only, limit, offset))

            return cur.fetchall()


def getUnreadCount(user_id):

    query = """
        SELECT COUNT(*) AS unread_count
        FROM notifications
        WHERE user_id = %s
          AND is_read = FALSE;
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, (user_id,))

            return cur.fetchone()["unread_count"]


def markNotificationRead(notification_id, user_id):

    query = """
        UPDATE notifications
        SET is_read = TRUE
        WHERE id = %s
          AND user_id = %s
        RETURNING *;
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, (notification_id, user_id))

            return cur.fetchone()


def markAllNotificationsRead(user_id):

    query = """
        UPDATE notifications
        SET is_read = TRUE
        WHERE user_id = %s
          AND is_read = FALSE;
    """

    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (user_id,))

            return cur.rowcount
