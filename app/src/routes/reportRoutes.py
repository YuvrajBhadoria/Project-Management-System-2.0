from fastapi import APIRouter, Depends
from uuid import UUID
from src.service import reportService
from src.core.dependencies import get_current_user

router = APIRouter()

@router.post("/projects/{project_id}/reports",status_code=202)
def requestProjectReport(project_id: UUID, current_user=Depends(get_current_user)):
    return reportService.requestProjectReport(project_id, current_user[0])

@router.get("/reports/{report_id}")
def getReportDetails(report_id: UUID, current_user=Depends(get_current_user)):
    return reportService.getReportDetails(report_id, current_user[0])
