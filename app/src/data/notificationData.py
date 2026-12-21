from psycopg.rows import dict_row


def createNotification(
    conn,
    task_id,
    user_id,
    notification_type,
    message
):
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
        cur.execute(
            query,
            (task_id, user_id, notification_type, message)
        )

        return cur.fetchone()