from src.jobs.tasks import send_task_assignment_notification , generate_project_report
import logging

logger = logging.getLogger(__name__)

def safe_send_task_assignment_notification(task_id, assigned_user):
    try:
        send_task_assignment_notification.delay(task_id, assigned_user)
        logger.info(f"Notification task for task {task_id} submitted successfully.")
        return True
    except Exception as e:
        logger.error(f"Error sending task assignment notification: {e}")
        return False

def safe_generate_project_report(report_id):
    try:
        generate_project_report.delay(report_id)
        logger.info(f"Report generation task for report {report_id} submitted successfully.")
        return True
    except Exception as e:
        logger.error(f"Error generating project report: {e}")
        return False