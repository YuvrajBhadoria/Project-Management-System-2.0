from psycopg.rows import dict_row
from src.data.activityData import record_task_activity
from src.data.database import pool
from src.models.Activity import ActivityEventType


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
                (project_id, user_id),
            )

            return cursor.fetchone()


def createTask(
    project_id,
    created_by,
    title,
    description=None,
    status="TODO",
    priority="MEDIUM",
    due_date=None,
    assigned_to=None,
):
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    """
                    INSERT INTO task_model (project_id, created_by, title, description, status, priority, due_date, assigned_to)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING *
                    """,
                    (
                        project_id,
                        created_by,
                        title,
                        description,
                        status,
                        priority,
                        due_date,
                        assigned_to,
                    ),
                )
                task = cursor.fetchone()

                record_task_activity(
                    cursor=cursor,
                    task_id=task["id"],
                    actor_id=created_by,
                    event_type=ActivityEventType.TASK_CREATED,
                    metadata={"title": task["title"]},
                )

                if assigned_to is not None:
                    record_task_activity(
                        cursor=cursor,
                        task_id=task["id"],
                        actor_id=created_by,
                        event_type=ActivityEventType.ASSIGNED,
                        metadata={"assigned_to": str(assigned_to)},
                    )

                return task


def updateTaskStatus(task_id, new_status, actor_id, old_status):
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    """
                    UPDATE task_model
                    SET status = %s, updated_at = CURRENT_TIMESTAMP
                    WHERE id = %s AND archived_at IS NULL
                    RETURNING *
                    """,
                    (new_status, task_id),
                )
                updated_task = cursor.fetchone()

                if updated_task is None:
                    return None

                if old_status != new_status:
                    record_task_activity(
                        cursor=cursor,
                        task_id=task_id,
                        actor_id=actor_id,
                        event_type=ActivityEventType.STATUS_CHANGED,
                        metadata={"from": old_status, "to": new_status},
                    )

                return updated_task


def updateTask(task_id, update_fields, actor_id, existing_task):
    allowed_fields = {
        "title",
        "description",
        "status",
        "priority",
        "due_date",
        "assigned_to",
    }
    safe_updates = {k: v for k, v in update_fields.items() if k in allowed_fields}

    if not safe_updates:
        return existing_task

    set_clauses = [f"{col} = %s" for col in safe_updates]
    values = list(safe_updates.values()) + [task_id]

    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    f"""
                    UPDATE task_model
                    SET {", ".join(set_clauses)}, updated_at = CURRENT_TIMESTAMP
                    WHERE id = %s AND archived_at IS NULL
                    RETURNING *
                    """,
                    tuple(values),
                )
                updated_task = cursor.fetchone()

                if updated_task is None:
                    return None

                # Log specific state transitions
                if (
                    "status" in safe_updates
                    and safe_updates["status"] != existing_task["status"]
                ):
                    record_task_activity(
                        cursor=cursor,
                        task_id=task_id,
                        actor_id=actor_id,
                        event_type=ActivityEventType.STATUS_CHANGED,
                        metadata={
                            "from": existing_task["status"],
                            "to": safe_updates["status"],
                        },
                    )

                if (
                    "priority" in safe_updates
                    and safe_updates["priority"] != existing_task["priority"]
                ):
                    record_task_activity(
                        cursor=cursor,
                        task_id=task_id,
                        actor_id=actor_id,
                        event_type=ActivityEventType.PRIORITY_CHANGED,
                        metadata={
                            "from": existing_task["priority"],
                            "to": safe_updates["priority"],
                        },
                    )

                if "assigned_to" in safe_updates and safe_updates[
                    "assigned_to"
                ] != existing_task.get("assigned_to"):
                    old_assignee = existing_task.get("assigned_to")
                    new_assignee = safe_updates["assigned_to"]
                    if new_assignee is None:
                        record_task_activity(
                            cursor=cursor,
                            task_id=task_id,
                            actor_id=actor_id,
                            event_type=ActivityEventType.UNASSIGNED,
                            metadata={"previous_assignee": str(old_assignee)},
                        )
                    else:
                        record_task_activity(
                            cursor=cursor,
                            task_id=task_id,
                            actor_id=actor_id,
                            event_type=ActivityEventType.ASSIGNED,
                            metadata={
                                "from": str(old_assignee) if old_assignee else None,
                                "to": str(new_assignee),
                            },
                        )

                # Log general detail edits (title, description, due_date)
                detail_fields = [
                    field
                    for field in ("title", "description", "due_date")
                    if field in safe_updates
                    and safe_updates[field] != existing_task.get(field)
                ]
                if detail_fields:
                    record_task_activity(
                        cursor=cursor,
                        task_id=task_id,
                        actor_id=actor_id,
                        event_type=ActivityEventType.TASK_UPDATED,
                        metadata={"updated_fields": detail_fields},
                    )

                return updated_task


def assignTask(task_id, assignee_id, actor_id, old_assignee_id):
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    """
                    UPDATE task_model
                    SET assigned_to = %s, updated_at = CURRENT_TIMESTAMP
                    WHERE id = %s AND archived_at IS NULL
                    RETURNING *
                    """,
                    (assignee_id, task_id),
                )
                updated_task = cursor.fetchone()

                if updated_task is None:
                    return None

                if assignee_id is None and old_assignee_id is not None:
                    record_task_activity(
                        cursor=cursor,
                        task_id=task_id,
                        actor_id=actor_id,
                        event_type=ActivityEventType.UNASSIGNED,
                        metadata={"previous_assignee": str(old_assignee_id)},
                    )
                elif assignee_id is not None and assignee_id != old_assignee_id:
                    record_task_activity(
                        cursor=cursor,
                        task_id=task_id,
                        actor_id=actor_id,
                        event_type=ActivityEventType.ASSIGNED,
                        metadata={
                            "from": str(old_assignee_id) if old_assignee_id else None,
                            "to": str(assignee_id),
                        },
                    )

                return updated_task


def archiveTask(task_id, actor_id):
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    """
                    UPDATE task_model
                    SET archived_at = CURRENT_TIMESTAMP
                    WHERE id = %s AND archived_at IS NULL
                    RETURNING *
                    """,
                    (task_id,),
                )
                archived_task = cursor.fetchone()

                if archived_task is None:
                    return None

                record_task_activity(
                    cursor=cursor,
                    task_id=task_id,
                    actor_id=actor_id,
                    event_type=ActivityEventType.TASK_ARCHIVED,
                    metadata={"title": archived_task["title"]},
                )

                return archived_task


def bulkUpdateTasks(project_id, task_ids, update_fields):

    allowed_fields = {"status", "priority", "assigned_to", "due_date"}

    set_clause = ", ".join(
        f"{field} = %s" for field in update_fields if field in allowed_fields
    )

    values = [
        value for field, value in update_fields.items() if field in allowed_fields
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
                tuple(values),
            )

            updated_tasks = cursor.fetchall()

            updated_ids = {task["id"] for task in updated_tasks}

            skipped_ids = [
                task_id for task_id in task_ids if task_id not in updated_ids
            ]

            return {
                "updated_count": len(updated_tasks),
                "updated_ids": list(updated_ids),
                "skipped_count": len(skipped_ids),
                "skipped_ids": skipped_ids,
            }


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
                (task_id,),
            )

            return cursor.fetchone()

def getOverdueTasks(conn):

    query = """
        SELECT
            id,
            project_id,
            assigned_to,
            title,
            due_date,
            status
        FROM task_model
        WHERE due_date < CURRENT_DATE
        AND status != 'completed'
        AND archived = FALSE
        ORDER BY due_date ASC;
    """

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query)
        return cur.fetchall()

def getUpcomingTasks(conn):

    query = """
        SELECT
            id,
            project_id,
            assigned_to,
            title,
            due_date,
            status
        FROM task_model

        WHERE due_date BETWEEN CURRENT_DATE AND CURRENT_DATE + 1
        AND status != 'completed'
        AND archived = FALSE
        AND assigned_to IS NOT NULL

        ORDER BY due_date ASC;
    """

    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query)
        return cur.fetchall()
    