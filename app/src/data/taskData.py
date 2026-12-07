from psycopg.rows import dict_row
from src.data.database import pool

def getProjectMember(project_id, user_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT *
                FROM project_members
                WHERE project_id = %s
                AND user_id = %s
                """,
                (project_id, user_id)
            )

            return cursor.fetchone()
        
def createTask(project_id, team_id, title, description, due_date, created_by):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO task_model (
                    project_id,
                    team_id,
                    title,
                    description,
                    due_date,
                    created_by
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (project_id,team_id, title, description, due_date, created_by)
            )

            return cursor.fetchone()

def getProjectTasks(project_id, status=None, priority=None, search=None):

    conditions = ["project_id = %s", "archived_at IS NULL"]
    values = [project_id]

    if status is not None:
        conditions.append("status = %s")
        values.append(status)

    if priority is not None:
        conditions.append("priority = %s")
        values.append(priority)
    
    if search is not None:
        conditions.append("title ILIKE %s")
        values.append(f"%{search}%")

    where_clause = " AND ".join(conditions)

    query = f"""
        SELECT *
        FROM task_model
        WHERE {where_clause}
        ORDER BY created_at DESC
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(query, values)
            return cursor.fetchall()
        
def getTaskById(task_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT *
                FROM task_model
                WHERE id = %s
                AND archived_at IS NULL
                """,
                (task_id,)
            )

            return cursor.fetchone()
        
def updateTask(task_id, updates):

    if not updates:
        return getTaskById(task_id)

    allowed_fields = {
        "title",
        "description",
        "due_date",
        "priority"
    }

    updates = {
        key: value
        for key, value in updates.items()
        if key in allowed_fields
    }

    if not updates:
        return getTaskById(task_id)

    set_clause = ", ".join(
        f"{column} = %s"
        for column in updates
    )

    set_clause += ", updated_at = CURRENT_TIMESTAMP"

    values = list(updates.values())
    values.append(task_id)

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                f"""
                UPDATE task_model
                SET {set_clause}
                WHERE id = %s
                AND archived_at IS NULL
                RETURNING *
                """,
                values
            )

            return cursor.fetchone()
        
def archiveTask(task_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE task_model
                SET archived_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                AND archived_at IS NULL
                RETURNING *
                """,
                (task_id,)
            )

            return cursor.fetchone()
        
def assignTask(task_id, user_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE task_model
                SET assigned_to = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                AND archived_at IS NULL
                RETURNING *
                """,
                (user_id, task_id)
            )

            return cursor.fetchone()
        
def updateTaskStatus(task_id, status):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE task_model
                SET status = %s,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
                AND archived_at IS NULL
                RETURNING *
                """,
                (status, task_id)
            )

            return cursor.fetchone()

def bulkUpdateTasks(project_id, task_ids, update_fields):


    allowed_fields = {
        "status",
        "priority",
        "assigned_to",
        "due_date"
    }

    set_clause = ", ".join(
        f"{field} = %s"
        for field in update_fields
        if field in allowed_fields
    )
    

    values = [
        value for field, value in update_fields.items()
        if field in allowed_fields
    ]

    values.extend([project_id, task_ids])

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            
            
            cursor.execute(
                f"""
                UPDATE task_model
                SET {set_clause},
                    updated_at = CURRENT_TIMESTAMP
                WHERE project_id = %s
                  AND id = ANY(%s)
                RETURNING id
                """,
                tuple(values)
            )

            updated_tasks = cursor.fetchall()

            updated_ids = {
                task["id"] for task in updated_tasks
            }

            skipped_ids = [
                task_id for task_id in task_ids
                if task_id not in updated_ids
            ]

            return {
                "updated_count": len(updated_tasks),
                "updated_ids": list(updated_ids),
                "skipped_count": len(skipped_ids),
                "skipped_ids": skipped_ids
            }
