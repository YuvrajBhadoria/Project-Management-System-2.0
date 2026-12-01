from fastapi import APIRouter, Depends
from uuid import UUID
from src.data import projectData, organizationData, teamData
from src.models.Project import ProjectCreate
from src.service import projectService
from src.core.dependencies import get_current_user
from src.models.Project import ProjectUpdate



router = APIRouter(prefix="/organizations")


@router.post("/{slug}/projects")
def createProject(
    slug: str,
    project: ProjectCreate,
    current_user=Depends(get_current_user)
):
    return projectService.createProject(
        slug,
        project,
        current_user[0]
    )


# GET /organizations/{org_id}/projects
@router.get("/{slug}/projects")
def getOrganizationProjects(
    slug: str,
    current_user=Depends(get_current_user)
):
    return projectService.getOrganizationProjects(
        slug,
        current_user[0]
    )


# GET /projects/{project_id}
@router.get("/projects/{project_id}")
def getProjectDetails(
    project_id: UUID,
    current_user=Depends(get_current_user)
):
    return projectService.getProjectDetails(
        project_id,
        current_user[0]
    )


# PATCH /projects/{project_id}
@router.patch("/projects/{project_id}")
def updateProject(
    project_id: UUID,
    updates: ProjectUpdate,
    current_user=Depends(get_current_user)
):
    project_updates = updates.model_dump(exclude_unset=True)

    return projectService.updateProject(
        project_id,
        project_updates,
        current_user[0]
    )


# DELETE /projects/{project_id}
@router.delete("/projects/{project_id}")
def archiveProject(
    project_id: UUID,
    current_user=Depends(get_current_user)
):
    return projectService.archiveProject(
        project_id,
        current_user[0]
    )


@router.post("/projects/{project_id}/members/{user_id}")
def addProjectMember(
    project_id: str,
    username: str,
    current_user = Depends(get_current_user)
):
    return projectService.addProjectMember(
        project_id,
        username,
        current_user[0]
    )


@router.get("/projects/{project_id}/members")
def getProjectMembers(
    project_id: str,
    current_user = Depends(get_current_user)
):
    return projectService.getProjectMembers(
        project_id,
        current_user[0]
    )


@router.get("/projects/{project_id}/members/{user_id}")
def getProjectMember(
    project_id: str,
    user_id: str,
    current_user = Depends(get_current_user)
):
    return projectService.getProjectMember(
        project_id,
        user_id,
        current_user[0]
    )


@router.delete("/projects/{project_id}/members/{user_id}")
def removeProjectMember(
    project_id: str,
    user_id: str,
    current_user = Depends(get_current_user)
):
    return projectService.removeProjectMember(
        project_id,
        user_id,
        current_user[0]
    )
