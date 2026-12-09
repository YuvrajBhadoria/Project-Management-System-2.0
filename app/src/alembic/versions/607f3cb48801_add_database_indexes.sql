-- TaskFlow: initial query-performance indexes
-- Run against a database where the TaskFlow tables already exist.
-- Primary-key and UNIQUE constraints on users/organizations are assumed
-- to already create their own indexes.
--
-- Execute with:
--   psql -U <username> -d <database_name> -f taskflow_indexes.sql
--
-- Review existing indexes before applying this migration to avoid duplicates
-- under different names.

BEGIN;

-- Organization membership:
-- Supports membership checks by (organization_id, user_id), prevents duplicates,
-- and supports listing organizations for a user.
CREATE UNIQUE INDEX IF NOT EXISTS idx_org_members_org_user
    ON organization_members (organization_id, user_id);

CREATE INDEX IF NOT EXISTS idx_org_members_user
    ON organization_members (user_id);

-- Teams:
-- Supports listing teams belonging to an organization.
CREATE INDEX IF NOT EXISTS idx_teams_organization
    ON teams (organization_id);

-- Team membership:
-- Supports membership checks and prevents duplicate team membership.
CREATE UNIQUE INDEX IF NOT EXISTS idx_team_members_team_user
    ON team_members (team_id, user_id);

CREATE INDEX IF NOT EXISTS idx_team_members_user
    ON team_members (user_id);

-- Projects:
-- Supports listing projects in an organization and projects assigned to a team.
CREATE INDEX IF NOT EXISTS idx_projects_organization
    ON projects (organization_id);

CREATE INDEX IF NOT EXISTS idx_projects_team
    ON projects (team_id);

-- Project membership:
-- Supports project access checks and prevents duplicate project membership.
CREATE UNIQUE INDEX IF NOT EXISTS idx_project_members_project_user
    ON project_members (project_id, user_id);

CREATE INDEX IF NOT EXISTS idx_project_members_user
    ON project_members (user_id);

-- Tasks:
-- These partial indexes cover active tasks only, matching TaskFlow's
-- archived_at IS NULL filtering convention.

-- Main project task lookup and project-scoped pagination.
CREATE INDEX IF NOT EXISTS idx_tasks_project_active
    ON tasks (project_id)
    WHERE archived_at IS NULL;

-- Project task filtering by status.
CREATE INDEX IF NOT EXISTS idx_tasks_project_status_active
    ON tasks (project_id, status)
    WHERE archived_at IS NULL;

-- Project task filtering by priority.
CREATE INDEX IF NOT EXISTS idx_tasks_project_priority_active
    ON tasks (project_id, priority)
    WHERE archived_at IS NULL;

-- Project task filtering/ordering by due date.
CREATE INDEX IF NOT EXISTS idx_tasks_project_due_active
    ON tasks (project_id, due_date)
    WHERE archived_at IS NULL;

-- User dashboard: active tasks assigned to a particular user.
CREATE INDEX IF NOT EXISTS idx_tasks_assigned_active
    ON tasks (assigned_to)
    WHERE archived_at IS NULL;

COMMIT;

-- Verify the indexes:
-- SELECT tablename, indexname, indexdef
-- FROM pg_indexes
-- WHERE schemaname = 'public'
-- ORDER BY tablename, indexname;
--testing