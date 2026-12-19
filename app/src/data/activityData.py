from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from src.data.database import pool
from src.models.Activity import ActivityEventType


def record_task_activity(cursor, task_id, actor_id, event_type, metadata=None):
    event_value = (
        event_type.value if isinstance(event_type, ActivityEventType)
        else event_type
    )
    
    
    cursor.execute(
        """
        INSERT INTO task_activity_logs (task_id, actor_id, event_type, metadata)
        VALUES (%s, %s, %s, %s)
        RETURNING *
        """,
        (task_id, actor_id, event_value, Jsonb(metadata or {})),
    )
    return cursor.fetchone()


def getTaskActivityLogs(task_id, limit=50, offset=0):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT
                    tal.id,
                    tal.task_id,
                    tal.actor_id,
                    u.username AS actor_username,
                    u.full_name AS actor_full_name,
                    tal.event_type,
                    tal.metadata,
                    tal.created_at
                FROM task_activity_logs tal
                LEFT JOIN users u ON tal.actor_id = u.id
                WHERE tal.task_id = %s
                ORDER BY tal.created_at ASC
                LIMIT %s OFFSET %s
                """,
                (task_id, limit, offset),
            )
            return cursor.fetchall()
