from src.data.database import pool
from psycopg.rows import dict_row


def createProject(
    organization_id,
    team_id,
    name,
    description,
    status,
    start_date,
    due_date,
    created_by
):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO projects (
                    organization_id,
                    team_id,
                    name,
                    description,
                    status,
                    start_date,
                    due_date,
                    created_by
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    organization_id,
                    team_id,
                    name,
                    description,
                    status,
                    start_date,
                    due_date,
                    created_by
                )
            )

            return cursor.fetchone()
        
def getOrganizationProjects(organization_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT *
                FROM projects
                WHERE organization_id = %s
                ORDER BY created_at DESC
                """,
                (organization_id,)
            )

            return cursor.fetchall()
        
def getProjectById(project_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT *
                FROM projects
                WHERE id = %s
                """,
                (project_id,)
            )

            return cursor.fetchone()
        
def getProjectMember(project_id, user_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT *
                FROM projects
                WHERE project_id = %s AND user_id = %s
                """,
                (project_id, user_id)
            )

            return cursor.fetchone()
        
def updateProject(project_id, updates):

    if not updates:
        return getProjectById(project_id)

    allowed_fields = {
        "name",
        "description",
        "team_id",
        "status",
        "start_date",
        "due_date"
    }

    # Only allow specific columns to be updated
    updates = {
        key: value
        for key, value in updates.items()
        if key in allowed_fields
    }

    if not updates:
        return getProjectById(project_id)

    set_clause = ", ".join(
        f"{column} = %s"
        for column in updates
    )

    values = list(updates.values())
    values.append(project_id)

    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                f"""
                UPDATE projects
                SET {set_clause}
                WHERE id = %s
                RETURNING *
                """,
                values
            )

            return cursor.fetchone()
        
def archiveProject(project_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE projects
                SET status = 'archived'
                WHERE id = %s
                RETURNING *
                """,
                (project_id,)
            )

            return cursor.fetchone()
        

def addProjectMember(project_id, user_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO project_members (project_id, user_id)
                VALUES (%s, %s)
                ON CONFLICT (project_id, user_id) DO NOTHING
                RETURNING *
                """,
                (project_id, user_id)
            )
            return cursor.fetchone()


def getProjectMembers(project_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT
                    pm.id,
                    pm.project_id,
                    pm.user_id,
                    u.username,
                    pm.joined_at
                FROM project_members pm
                JOIN users u ON pm.user_id = u.id
                WHERE pm.project_id = %s
                ORDER BY pm.joined_at ASC
                """,
                (project_id,)
            )
            return cursor.fetchall()


def getProjectMember(project_id, user_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT *
                FROM project_members
                WHERE project_id = %s AND user_id = %s
                """,
                (project_id, user_id)
            )
            return cursor.fetchone()


def removeProjectMember(project_id, user_id):
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                DELETE FROM project_members
                WHERE project_id = %s AND user_id = %s
                RETURNING *
                """,
                (project_id, user_id)
            )
            return cursor.fetchone()
