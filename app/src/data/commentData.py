from psycopg.rows import dict_row
from src.data.database import pool


def createComment(task_id, user_id, content):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO task_comments (task_id, user_id, content)
                VALUES (%s, %s, %s)
                RETURNING *
                """,
                (task_id, user_id, content)
            )
            return cursor.fetchone()


def getTaskComments(task_id, limit, offset):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT COUNT(*) AS total
                FROM task_comments
                WHERE task_id = %s
                """,
                (task_id,)
            )
            total = cursor.fetchone()["total"]

            cursor.execute(
                """
                SELECT
                    tc.id,
                    tc.task_id,
                    tc.user_id,
                    u.username,
                    tc.content,
                    tc.created_at,
                    tc.updated_at
                FROM task_comments tc
                JOIN users u ON tc.user_id = u.id
                WHERE tc.task_id = %s
                ORDER BY tc.created_at ASC
                LIMIT %s OFFSET %s
                """,
                (task_id, limit, offset)
            )
            comments = cursor.fetchall()

            return {
                "total": total,
                "comments": comments
            }


def getCommentById(comment_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT *
                FROM task_comments
                WHERE id = %s
                """,
                (comment_id,)
            )
            return cursor.fetchone()


def updateComment(comment_id, content):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE task_comments
                SET content = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                RETURNING *
                """,
                (content, comment_id)
            )
            return cursor.fetchone()


def deleteComment(comment_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                DELETE FROM task_comments
                WHERE id = %s
                RETURNING *
                """,
                (comment_id,)
            )
            return cursor.fetchone()