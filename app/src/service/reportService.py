from src.service.taskService import checkProjectAccess
from src.data import reportData
from fastapi import HTTPException
from src.jobs import jobHelpers

def requestProjectReport(project_id, current_user_id):
    if not checkProjectAccess(project_id, current_user_id):
        raise ValueError("User is not authorized to make report requests for this project.")

    report = reportData.createReport(project_id, current_user_id)
    
    if report is None:
        raise HTTPException(status_code=500, detail="Failed to create report request.")
    
    submitted = jobHelpers.safe_generate_project_report(str(report["id"]))
    
    if not submitted:
        reportData.updateReportStatus(
            report["id"],
            status="failed",
            error_message="Failed to submit report generation task"
        )

        raise HTTPException(
            status_code=503,
            detail="Report generation service unavailable"
        )   

    return {
    "report_id": str(report["id"]),
    "status": report["status"]
    }
    
def getReportDetails(report_id, current_user_id):
    report = reportData.getReportById(report_id)
    
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found.")
    
    project_id = report["project_id"]
    
    checkProjectAccess(project_id, current_user_id)
    
    return report
