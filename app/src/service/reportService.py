from src.service.taskService import checkProjectAccess
from src.data import reportData
from fastapi import HTTPException
from src.jobs import jobHelpers

def requestProjectReport(project_id, current_user_id):

    checkProjectAccess(project_id, current_user_id)

    report = reportData.createReport(
        project_id,
        current_user_id
    )
    if reportData is None:
        HTTPException(status_code=401,detail="Failed to create report")
    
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
