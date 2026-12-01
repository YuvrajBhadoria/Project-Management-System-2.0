from fastapi import HTTPException
from src.data import organizationData
from src.data import teamData
from src.data import projectData
from src.data import userData

def createProject(slug, project, current_user_id):

    # 1. Find organization using slug
    org = organizationData.getOrganization(slug)

    if org is None:
        raise HTTPException(
            status_code=404,
            detail="Organization not found"
        )

    # 2. Check whether current user belongs to organization
    membership = organizationData.getOrganizationMember(
        org["id"],
        current_user_id
    )

    if membership is None:
        raise HTTPException(
            status_code=403,
            detail="You are not a member of this organization"
        )

    # 3. If team_id is provided, verify that team belongs to this organization
    if project.team_id is not None:

        team = teamData.getTeamById(project.team_id)

        if team is None or team["organization_id"] != org["id"]:
            raise HTTPException(
                status_code=404,
                detail="Team not found in this organization"
            )

    # 4. Validate project dates
    if (
        project.start_date is not None
        and project.due_date is not None
        and project.due_date < project.start_date
    ):
        raise HTTPException(
            status_code=400,
            detail="Due date cannot be earlier than start date"
        )

    # 5. Create project
    result = projectData.createProject(
        organization_id=org["id"],
        team_id=project.team_id,
        name=project.name,
        description=project.description,
        status=project.status,
        start_date=project.start_date,
        due_date=project.due_date,
        created_by=current_user_id
    )

    return result


def getOrganizationProjects(slug, current_user_id):

    org = organizationData.getOrganization(slug)
    
    
    org_member = organizationData.getOrganizationMember(
        org["id"],
        current_user_id
    )

    if org_member is None:
        raise HTTPException(
            status_code=403,
            detail="You are not a member of this organization"
        )

    return projectData.getOrganizationProjects(org["id"])

def getProjectDetails(project_id, current_user_id):

    project = projectData.getProjectById(project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found"
        )

    org_member = organizationData.getOrganizationMember(
        project["organization_id"],
        current_user_id
    )

    if org_member is None:
        raise HTTPException(
            status_code=403,
            detail="You are not authorized to access this project"
        )

    return project

def updateProject(project_id, updates, current_user_id):

    project = projectData.getProjectById(project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found"
        )

    # Check organization membership
    org_member = organizationData.getOrganizationMember(
        project["organization_id"],
        current_user_id
    )

    if org_member is None:
        raise HTTPException(
            status_code=403,
            detail="You are not authorized to update this project"
        )

    # Only owner, admin, or project creator can update
    if (
        org_member["role"] not in ["owner", "admin"]
        and project["created_by"] != current_user_id
    ):
        raise HTTPException(
            status_code=403,
            detail="You don't have permission to update this project"
        )

    # Validate team belongs to the same organization
    if "team_id" in updates and updates["team_id"] is not None:

        team = teamData.getTeamById(updates["team_id"])

        if (
            team is None
            or team["organization_id"] != project["organization_id"]
        ):
            raise HTTPException(
                status_code=400,
                detail="Team must belong to the same organization"
            )

    # Validate dates using updated values or existing values
    start_date = updates.get("start_date", project["start_date"])
    due_date = updates.get("due_date", project["due_date"])

    if (
        start_date is not None
        and due_date is not None
        and due_date < start_date
    ):
        raise HTTPException(
            status_code=400,
            detail="Due date cannot be earlier than start date"
        )

    return projectData.updateProject(project_id, updates)

def archiveProject(project_id, current_user_id):

    project = projectData.getProjectById(project_id)

    if project is None:
        raise HTTPException(
            status_code=404,
            detail="Project not found"
        )

    org_member = organizationData.getOrganizationMember(
        project["organization_id"],
        current_user_id
    )

    if org_member is None:
        raise HTTPException(
            status_code=403,
            detail="You are not authorized to archive this project"
        )

    # Only owner, admin, or project creator can archive
    if (
        org_member["role"] not in ["owner", "admin"]
        and project["created_by"] != current_user_id
    ):
        raise HTTPException(
            status_code=403,
            detail="You don't have permission to archive this project"
        )

    if project["status"] == "archived":
        raise HTTPException(
            status_code=400,
            detail="Project is already archived"
        )

    return projectData.archiveProject(project_id)


def addProjectMember(project_id, username, current_user_id):

    user= userData.getUserByUsername(username)
    user_id = user[0]
    
    project = projectData.getProjectById(project_id)

    if project is None:
        raise HTTPException(404, "Project not found")

    # Check whether the requesting user belongs to the organization
    requester = organizationData.getOrganizationMember(
        project["organization_id"],
        current_user_id
    )

    if requester is None:
        raise HTTPException(403, "You don't belong to this organization")

    # Check whether the user being added belongs to the organization
    target = organizationData.getOrganizationMember(
        project["organization_id"],
        user_id
    )

    if target is None:
        raise HTTPException(403, "User doesn't belong to this organization")

    result = projectData.addProjectMember(project_id, user_id)

    if result is None:
        raise HTTPException(409, "User is already a project member")

    return result


def getProjectMembers(project_id, current_user_id):

    project = projectData.getProjectById(project_id)

    if project is None:
        raise HTTPException(404, "Project not found")

    membership = projectData.getProjectMember(project_id, current_user_id)

    if membership is None:
        raise HTTPException(403, "You are not a project member")

    return projectData.getProjectMembers(project_id)


def getProjectMember(project_id, user_id, current_user_id):

    project = projectData.getProjectById(project_id)

    if project is None:
        raise HTTPException(404, "Project not found")

    membership = projectData.getProjectMember(project_id, current_user_id)

    if membership is None:
        raise HTTPException(403, "You are not a project member")

    result = projectData.getProjectMember(project_id, user_id)

    if result is None:
        raise HTTPException(404, "Project member not found")

    return result


def removeProjectMember(project_id, user_id, current_user_id):

    project = projectData.getProjectById(project_id)

    if project is None:
        raise HTTPException(404, "Project not found")

    requester = organizationData.getOrganizationMember(
        project["organization_id"],
        current_user_id
    )

    if requester is None:
        raise HTTPException(403, "You don't belong to this organization")

    result = projectData.removeProjectMember(project_id, user_id)

    if result is None:
        raise HTTPException(404, "Project member not found")

    return {"message": "Project member removed successfully"}
