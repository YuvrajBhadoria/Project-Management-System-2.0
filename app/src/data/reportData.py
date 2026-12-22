from src.data.database import pool
from psycopg.rows import dict_row

from psycopg.types.json import Jsonb
from src.data import outboxData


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

        with conn.transaction():

            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(query, (project_id, requested_by))
                report = cur.fetchone()

            outboxData.createEvent(
                conn,
                event_type="report.requested",
                payload={
                    "report_id": str(report["id"])
                }
            )

        return report
        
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
def claimReport(report_id):
    query = """
        UPDATE project_reports
        SET status = 'processing',
            attempts = attempts + 1,
            processing_started_at = NOW(),
            next_attempt_at = NULL
        WHERE id = %s
          AND status = 'pending'
          AND attempts < 3
          AND (
              next_attempt_at IS NULL
              OR next_attempt_at <= NOW()
          )
        RETURNING *;
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, (report_id,))
            return cur.fetchone()
        
def completeReport(report_id, attempt, result):
    query = """
        UPDATE project_reports
        SET status = 'completed',
            result = %s,
            completed_at = NOW(),
            error_message = NULL
        WHERE id = %s
          AND status = 'processing'
          AND attempts = %s
        RETURNING *;
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, (Jsonb(result), report_id, attempt))
            return cur.fetchone()
        
        
def failReport(report_id, attempt, error_message):
    query = """
        UPDATE project_reports
        SET status = 'failed',
            error_message = %s,
            completed_at = NOW()
        WHERE id = %s
          AND status = 'processing'
          AND attempts = %s
        RETURNING *;
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, (error_message, report_id, attempt))
            return cur.fetchone()
        
def recoverAbandonedReports(lease_seconds=120, max_attempts=3):
    query = """
        UPDATE project_reports
        SET
            status = CASE
                WHEN attempts >= %s THEN 'failed'::report_status
                ELSE 'pending'::report_status
            END,
            error_message = CASE
                WHEN attempts >= %s THEN 'Maximum attempts exceeded'
                ELSE NULL
            END,
            completed_at = CASE
                WHEN attempts >= %s THEN NOW()
                ELSE NULL
            END,
            processing_started_at = NULL
        WHERE status = 'processing'
          AND COALESCE(processing_started_at, created_at)
              <= NOW() - (%s * INTERVAL '1 second')
        RETURNING id, status, attempts;
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                query,
                (max_attempts, max_attempts, max_attempts, lease_seconds)
            )
            return cur.fetchall()
        
def getPendingReports(grace_seconds=60):

    query = """
        SELECT r.id, r.attempts
        FROM project_reports r
        WHERE r.status = 'pending'
          AND r.attempts < 3
          AND (
              (
                  r.next_attempt_at IS NULL
                  AND r.created_at <=
                      NOW() - (%s * INTERVAL '1 second')
              )
              OR r.next_attempt_at <= NOW()
          )
          AND NOT EXISTS (
              SELECT 1
              FROM outbox_events e
              WHERE e.event_type = 'report.requested'
                AND e.payload->>'report_id' = r.id::text
                AND e.published_at IS NULL
          );
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, (grace_seconds,))
            return cur.fetchall()
        
def scheduleReportRetry(report_id, attempt, delay_seconds):
    query = """
        UPDATE project_reports
        SET status = 'pending',
            processing_started_at = NULL,
            next_attempt_at = NOW() + (%s * INTERVAL '1 second')
        WHERE id = %s
          AND status = 'processing'
          AND attempts = %s
          AND attempts < 3
        RETURNING *;
    """

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                query,
                (delay_seconds, report_id, attempt)
            )
            return cur.fetchone()