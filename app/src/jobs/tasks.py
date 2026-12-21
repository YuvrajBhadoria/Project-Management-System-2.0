from src.jobs.celery_app import celery_app
from time import sleep
from src.data import reportData
import logging
from src.data.jobLocks import advisory_lock
import random
logger = logging.getLogger(__name__)
from src.data import taskData, notificationData
from psycopg import OperationalError
from psycopg.errors import DeadlockDetected, SerializationFailure
from psycopg_pool import PoolTimeout

MAX_REPORT_ATTEMPTS = 3

RETRYABLE_REPORT_ERRORS = (
    OperationalError,
    DeadlockDetected,
    SerializationFailure,
    PoolTimeout,
)


# Define unique lock IDs for different tasks
OVERDUE_TASKS_LOCK = 1001
DEADLINE_REMINDERS_LOCK = 1002
WEEKLY_REPORTS_LOCK = 1003
CLEANUP_LOCK = 1004


@celery_app.task
def add(x, y):
    result = x + y
    # Simulate a long-running task
    return result


@celery_app.task
def send_task_assignment_notification(task_id, assigned_user):
    # Simulate sending a notification (e.g., email, push notification)

    logger.info(f"Sending notification for task {task_id} to user {assigned_user}")
    # Simulate some delay
    logger.info(f"Notification sent for task {task_id} to user {assigned_user}")

    return True


@celery_app.task(
    bind=True,
    acks_late=True,
    reject_on_worker_lost=True,
    max_retries=2
)
def generate_project_report(self,report_id):
    # Simulate generating a report for the project
    report = reportData.claimReport(report_id)

    if report is None:
        existing_report = reportData.getReportById(report_id)

        if existing_report is None:
            logger.error(f"Report {report_id} does not exist.")
            raise ValueError(f"Report {report_id} not found.")

        status = existing_report["status"]

        if status == "processing":
            logger.info(f"Report {report_id} is already being processed. Skipping duplicate job.")
            return None

        if status == "completed":
            logger.info(f"Report {report_id} is already completed. Returning stored result.")
            return existing_report["result"]

        if status == "failed":
            logger.warning(f"Report {report_id} previously failed. Skipping execution.")
            return None

        logger.warning(f"Could not claim report {report_id}. Current status: {status}")
        return None

    logger.info(f"Successfully claimed report {report_id}.")
            
    attempt = report["attempts"]
    project_id = report["project_id"]
    logger.info(f"Generating report for report {report_id}. Attempt: {attempt}")

    try:
        if attempt < 3:
            raise SerializationFailure("Simulated temporary database error")
        
        generated_report = reportData.getProjectReport(project_id)

        if generated_report is None:
            raise ValueError(f"Failed to generate report {report_id}.")
        
        completed_report = reportData.completeReport(
            report_id,
            attempt,
            generated_report
        )
        
        if completed_report is None:
            logger.warning(
                f"Report {report_id}: attempt {attempt} lost ownership."
                "Discarding generated result.")
            return None
            
        logger.info(f"Report {report_id} completed on attempt {attempt}.")
        
        
        return generated_report
    
    except Exception as e:

        logger.exception(
            f"Report {report_id} failed on attempt {attempt}."
        )

        if (
            isinstance(e, RETRYABLE_REPORT_ERRORS)
            and attempt < MAX_REPORT_ATTEMPTS
            and self.request.retries < self.max_retries
        ):
            delay = min(5 * (2 ** (attempt - 1)), 60)

            try:
                scheduled_report = reportData.scheduleReportRetry(
                    report_id,
                    attempt,
                    delay
                )

            except Exception:
                logger.exception(
                    f"Could not persist retry state for report {report_id}."
                )

            else:
                if scheduled_report is None:
                    logger.warning(
                        f"Report {report_id}: retry rejected. "
                        "Ownership lost or retry limit reached."
                    )
                    return None

                logger.info(
                    f"Retrying report {report_id} in {delay} seconds."
                )

                raise self.retry(exc=e, countdown=delay)

            raise

        try:
            failed_report = reportData.failReport(
                report_id,
                attempt,
                error_message="Error generating report"
            )

            if failed_report is None:
                logger.warning(
                    f"Report {report_id}: attempt {attempt} lost ownership."
                )

        except Exception:
            logger.exception(
                f"Could not persist failure for report {report_id}."
            )

        raise



def process_task_reminders(lock_id, fetch_tasks, notification_type, message_builder):

    created_count = 0
    duplicate_count = 0
    unassigned_count = 0

    with advisory_lock(lock_id) as conn:
        if conn is None:
            logger.info(f"Lock unavailable. Skipping {message_builder}")
            return

        logger.info(f"Lock is aquired for {message_builder}")
        fetched_tasks = fetch_tasks(conn)

        logger.info(f"Found {len(fetched_tasks)} {message_builder}.")

        for task in fetched_tasks:

            if task["assigned_to"] is None:
                unassigned_count += 1
                continue

            notification = notificationData.createNotification(
                conn,
                task["id"],
                task["assigned_to"],
                f"{notification_type}",
                message_builder(task),
            )

            if notification is None:
                duplicate_count += 1
            else:
                created_count += 1

    # Transaction committed and advisory lock released
    logger.info(f"Created {created_count} notifications.")
    logger.info(f"Skipped {duplicate_count} duplicate notifications.")
    logger.info(f"Skipped {unassigned_count} unassigned tasks.")
    logger.info(f"{message_builder} tasks checked successfully.")

    return {
        "total_tasks": len(fetched_tasks),
        "created": created_count,
        "duplicates": duplicate_count,
        "unassigned": unassigned_count,
    }


@celery_app.task
def check_overdue_tasks():

    try:

        return process_task_reminders(
            OVERDUE_TASKS_LOCK,
            taskData.getOverdueTasks,
            "overdue",
            lambda task: f"Your task '{task['title']}' is overdue.",
        )

    except Exception:
        logger.exception("Error while checking overdue tasks.")
        raise


@celery_app.task
def check_upcoming_deadlines():
    try:
        return process_task_reminders(
            DEADLINE_REMINDERS_LOCK,
            taskData.getUpcomingTasks,
            "deadline",
            lambda task: f"Your task '{task['title']}' is due on {task['due_date']}.",
        )

    except Exception:
        logger.exception("Error while checking upcoming deadlines.")
        raise
    
import random


@celery_app.task(bind=True, max_retries=5)
def test_retry(self):

    attempt = self.request.retries

    logger.info(f"Attempt number: {attempt + 1}")

    if attempt == 5:
        logger.info("Task completed successfully.")
        return "Success"

    # Exponential backoff with a maximum delay of 60 seconds
    backoff = min(2 * (2 ** attempt), 60)

    # Apply full jitter
    delay = random.uniform(0, backoff)

    logger.info("Simulated temporary failure.")
    logger.info(f"Backoff: {backoff}s")
    logger.info(f"Retrying in {delay:.2f} seconds.")

    raise self.retry(
        exc=RuntimeError("Simulated temporary failure"),
        countdown=delay
    )
    

@celery_app.task
def recover_abandoned_reports():

    recovered_count = 0
    failed_count = 0
    submitted_count = 0
    submission_failed_count = 0

    logger.info("Checking for abandoned reports.")

    try:
        reports = reportData.recoverAbandonedReports(
            lease_seconds=120,
            max_attempts=3
        )

        for report in reports:

            if report["status"] == "pending":
                recovered_count += 1

                logger.info(
                    f"Recovered report {report['id']}. "
                    f"Previous attempts: {report['attempts']}"
                )

            elif report["status"] == "failed":
                failed_count += 1

                logger.warning(
                    f"Report {report['id']} exceeded maximum attempts."
                )

        pending_reports = reportData.getPendingReports(
            grace_seconds=60
        )

        for report in pending_reports:
            report_id = str(report["id"])

            try:
                generate_project_report.delay(report_id)

                submitted_count += 1

                logger.info(f"Resubmitted report {report_id}.")

            except Exception:
                submission_failed_count += 1

                logger.exception(
                    f"Failed to resubmit report {report_id}."
                )

        logger.info(
            f"Recovery completed: "
            f"recovered={recovered_count}, "
            f"failed={failed_count}, "
            f"submitted={submitted_count}, "
            f"submission_failed={submission_failed_count}"
        )

        return {
            "recovered": recovered_count,
            "failed": failed_count,
            "submitted": submitted_count,
            "submission_failed": submission_failed_count
        }

    except Exception:
        logger.exception("Abandoned report recovery failed.")
        raise