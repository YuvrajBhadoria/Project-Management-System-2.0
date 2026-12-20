from src.data.database import pool
from psycopg.rows import dict_row

from psycopg.types.json import Jsonb
def createReport(project_id, requested_by):

    query = """
        INSERT INTO project_reports (
            project_id,
            requested_by
        )
        VALUES (%s, %s)
        RETURNING *;
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, (project_id, requested_by))
            return cur.fetchone()
        
def getReportById(report_id):

    query = """
        SELECT *
        FROM project_reports
        WHERE id = %s;
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, (report_id,))
            return cur.fetchone()
        


def updateReportStatus(
    report_id,
    status,
    result=None,
    error_message=None
):

    query = """
        UPDATE project_reports
        SET
            status = %s,
            result = %s,
            error_message = %s,
            completed_at = CASE
                WHEN %s IN ('completed', 'failed')
                THEN CURRENT_TIMESTAMP
                ELSE NULL
            END
        WHERE id = %s
        RETURNING *;
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                query,
                (
                    status,
                    Jsonb(result) if result is not None else None,
                    error_message,
                    status,
                    report_id
                )
            )

            return cur.fetchone()



def getProjectReport(project_id):

    query = """
        SELECT
            COUNT(*) AS total_tasks,

            COUNT(*) FILTER (
                WHERE status = 'completed'
            ) AS completed_tasks,

            COUNT(*) FILTER (
                WHERE status = 'todo'
            ) AS pending_tasks,

            COUNT(*) FILTER (
                WHERE status = 'in_progress'
            ) AS in_progress_tasks,

            COUNT(*) FILTER (
                WHERE due_date < CURRENT_DATE
                AND status != 'completed'
            ) AS overdue_tasks

        FROM task_model

        WHERE project_id = %s
        AND archived = FALSE;
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, (project_id,))
            result = cur.fetchone()

    total = result["total_tasks"]

    result["completion_percentage"] = (
        round(result["completed_tasks"] / total * 100, 2)
        if total > 0 else 0.0
    )

    return result