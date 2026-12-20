from src.jobs.celery_app import celery_app
from time import sleep
from src.data import reportData
import logging

logger = logging.getLogger(__name__)

@celery_app.task
def add(x, y):
    result = x + y
    sleep(5)  # Simulate a long-running task
    return result
    
@celery_app.task
def send_task_assignment_notification(task_id, assigned_user):
    # Simulate sending a notification (e.g., email, push notification)
    
    logger.info(f"Sending notification for task {task_id} to user {assigned_user}")
    sleep(5)  # Simulate some delay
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

        project_id = report['project_id']
        
        logger.info(f"Generating report for report {report_id}")
    
        generated_report = reportData.getProjectReport(project_id)
        
        reportData.updateReportStatus(report_id, status="completed", result=generated_report)
    except Exception:
        reportData.updateReportStatus(report_id, status="failed", error_message="Error generating report")
        
        raise
       
    return generated_report