from src.jobs.celery_app import celery_app
from time import sleep
from src.data import reportData
import logging
from src.data.jobLocks import advisory_lock

logger = logging.getLogger(__name__)
from src.data import taskData, notificationData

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


@celery_app.task
def generate_project_report(report_id):
    # Simulate generating a report for the project
    report = reportData.getReportById(report_id)
    if report is None:
        raise ValueError(f"Report with ID {report_id} not found.")
    try:

        reportData.updateReportStatus(report_id, status="processing")

        project_id = report["project_id"]

        logger.info(f"Generating report for report {report_id}")

        generated_report = reportData.getProjectReport(project_id)

        reportData.updateReportStatus(
            report_id, status="completed", result=generated_report
        )
    except Exception:
        reportData.updateReportStatus(
            report_id, status="failed", error_message="Error generating report"
        )

        raise

    return generated_report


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
