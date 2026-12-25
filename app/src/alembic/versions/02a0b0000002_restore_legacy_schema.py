"""Restore legacy TaskFlow schema between organizations and reports.

DDL taken from the supplied PostgreSQL schema-only dump.
Existing users, organizations, reports and notifications are handled by other revisions.
"""

from alembic import op

revision = "02a0b0000002"
down_revision = "7149bcd83c45"
branch_labels = None
depends_on = None

STATEMENTS = (
    'CREATE TABLE public.health (\n    status text NOT NULL\n);',
    'CREATE TABLE public.outbox_events (\n    id uuid DEFAULT gen_random_uuid() NOT NULL,\n    event_type character varying(100) NOT NULL,\n    payload jsonb NOT NULL,\n    created_at timestamp with time zone DEFAULT now() NOT NULL,\n    published_at timestamp with time zone,\n    attempts integer DEFAULT 0 NOT NULL,\n    next_attempt_at timestamp with time zone DEFAULT now() NOT NULL,\n    error_message text\n);',
    'CREATE TABLE public.project_members (\n    id uuid DEFAULT gen_random_uuid() NOT NULL,\n    project_id uuid NOT NULL,\n    user_id uuid NOT NULL,\n    joined_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP\n);',
    "CREATE TABLE public.projects (\n    id uuid DEFAULT gen_random_uuid() NOT NULL,\n    organization_id uuid NOT NULL,\n    team_id uuid,\n    name character varying(100) NOT NULL,\n    description text,\n    status character varying(30) DEFAULT 'planned'::character varying NOT NULL,\n    start_date date,\n    due_date date,\n    created_by uuid NOT NULL,\n    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,\n    CONSTRAINT check_project_dates CHECK (((due_date IS NULL) OR (start_date IS NULL) OR (due_date >= start_date)))\n);",
    "CREATE TABLE public.task_activity_logs (\n    id uuid DEFAULT gen_random_uuid() NOT NULL,\n    task_id uuid NOT NULL,\n    actor_id uuid,\n    event_type character varying(100) NOT NULL,\n    metadata jsonb DEFAULT '{}'::jsonb NOT NULL,\n    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,\n    CONSTRAINT chk_event_type_not_empty CHECK ((length(TRIM(BOTH FROM event_type)) > 0))\n);",
    'CREATE TABLE public.task_comments (\n    id uuid DEFAULT gen_random_uuid() NOT NULL,\n    task_id uuid NOT NULL,\n    user_id uuid NOT NULL,\n    content text NOT NULL,\n    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,\n    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL\n);',
    "CREATE TABLE public.task_model (\n    id uuid DEFAULT gen_random_uuid() NOT NULL,\n    project_id uuid NOT NULL,\n    team_id uuid,\n    title character varying(255) NOT NULL,\n    description text,\n    status character varying(30) DEFAULT 'planned'::character varying NOT NULL,\n    assigned_to uuid,\n    created_by uuid NOT NULL,\n    due_date timestamp without time zone,\n    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,\n    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,\n    priority character varying(20) DEFAULT 'MEDIUM'::character varying,\n    archived boolean DEFAULT false NOT NULL,\n    archived_at timestamp without time zone,\n    CONSTRAINT valid_task_priority CHECK (((priority)::text = ANY ((ARRAY['LOW'::character varying, 'MEDIUM'::character varying, 'HIGH'::character varying, 'URGENT'::character varying])::text[])))\n);",
    'CREATE TABLE public.task_read_acl (\n    singleton boolean NOT NULL,\n    revision uuid DEFAULT gen_random_uuid() NOT NULL,\n    CONSTRAINT task_read_acl_singleton_check CHECK (singleton)\n);',
    'CREATE TABLE public.teams (\n    id uuid DEFAULT gen_random_uuid() NOT NULL,\n    organization_id uuid NOT NULL,\n    name character varying(100) NOT NULL,\n    description text,\n    created_by uuid NOT NULL,\n    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL\n);',
    'CREATE TABLE public.teams_members (\n    id uuid DEFAULT gen_random_uuid() NOT NULL,\n    team_id uuid NOT NULL,\n    user_id uuid NOT NULL,\n    joined_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP NOT NULL\n);',
    'ALTER TABLE ONLY public.outbox_events\n    ADD CONSTRAINT outbox_events_pkey PRIMARY KEY (id);',
    'ALTER TABLE ONLY public.project_members\n    ADD CONSTRAINT project_members_pkey PRIMARY KEY (id);',
    'ALTER TABLE ONLY public.project_members\n    ADD CONSTRAINT project_members_project_id_user_id_key UNIQUE (project_id, user_id);',
    'ALTER TABLE ONLY public.projects\n    ADD CONSTRAINT projects_pkey PRIMARY KEY (id);',
    'ALTER TABLE ONLY public.task_activity_logs\n    ADD CONSTRAINT task_activity_logs_pkey PRIMARY KEY (id);',
    'ALTER TABLE ONLY public.task_comments\n    ADD CONSTRAINT task_comments_pkey PRIMARY KEY (id);',
    'ALTER TABLE ONLY public.task_model\n    ADD CONSTRAINT task_model_pkey PRIMARY KEY (id);',
    'ALTER TABLE ONLY public.task_read_acl\n    ADD CONSTRAINT task_read_acl_pkey PRIMARY KEY (singleton);',
    'ALTER TABLE ONLY public.teams_members\n    ADD CONSTRAINT teams_members_pkey PRIMARY KEY (id);',
    'ALTER TABLE ONLY public.teams\n    ADD CONSTRAINT teams_pkey PRIMARY KEY (id);',
    'ALTER TABLE ONLY public.teams_members\n    ADD CONSTRAINT uq_team_members_team_user UNIQUE (team_id, user_id);',
    'CREATE INDEX idx_outbox_unpublished ON public.outbox_events USING btree (next_attempt_at, created_at) WHERE (published_at IS NULL);',
    'CREATE INDEX idx_task_activity_logs_actor ON public.task_activity_logs USING btree (actor_id);',
    'CREATE INDEX idx_task_activity_logs_task_created ON public.task_activity_logs USING btree (task_id, created_at DESC);',
    'CREATE INDEX idx_task_comments_task_created_at ON public.task_comments USING btree (task_id, created_at);',
    'ALTER TABLE ONLY public.project_members\n    ADD CONSTRAINT project_members_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;',
    'ALTER TABLE ONLY public.project_members\n    ADD CONSTRAINT project_members_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;',
    'ALTER TABLE ONLY public.projects\n    ADD CONSTRAINT projects_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE RESTRICT;',
    'ALTER TABLE ONLY public.projects\n    ADD CONSTRAINT projects_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organizations(id) ON DELETE CASCADE;',
    'ALTER TABLE ONLY public.projects\n    ADD CONSTRAINT projects_team_id_fkey FOREIGN KEY (team_id) REFERENCES public.teams(id) ON DELETE SET NULL;',
    'ALTER TABLE ONLY public.task_activity_logs\n    ADD CONSTRAINT task_activity_logs_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.users(id) ON DELETE SET NULL;',
    'ALTER TABLE ONLY public.task_activity_logs\n    ADD CONSTRAINT task_activity_logs_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.task_model(id) ON DELETE CASCADE;',
    'ALTER TABLE ONLY public.task_comments\n    ADD CONSTRAINT task_comments_task_id_fkey FOREIGN KEY (task_id) REFERENCES public.task_model(id) ON DELETE CASCADE;',
    'ALTER TABLE ONLY public.task_comments\n    ADD CONSTRAINT task_comments_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE RESTRICT;',
    'ALTER TABLE ONLY public.task_model\n    ADD CONSTRAINT task_model_assigned_to_fkey FOREIGN KEY (assigned_to) REFERENCES public.users(id) ON DELETE SET NULL;',
    'ALTER TABLE ONLY public.task_model\n    ADD CONSTRAINT task_model_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE RESTRICT;',
    'ALTER TABLE ONLY public.task_model\n    ADD CONSTRAINT task_model_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;',
    'ALTER TABLE ONLY public.task_model\n    ADD CONSTRAINT task_model_team_id_fkey FOREIGN KEY (team_id) REFERENCES public.teams(id) ON DELETE SET NULL;',
    'ALTER TABLE ONLY public.teams\n    ADD CONSTRAINT teams_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE RESTRICT;',
    'ALTER TABLE ONLY public.teams_members\n    ADD CONSTRAINT teams_members_team_id_fkey FOREIGN KEY (team_id) REFERENCES public.teams(id) ON DELETE CASCADE;',
    'ALTER TABLE ONLY public.teams_members\n    ADD CONSTRAINT teams_members_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;',
    'ALTER TABLE ONLY public.teams\n    ADD CONSTRAINT teams_organization_id_fkey FOREIGN KEY (organization_id) REFERENCES public.organizations(id) ON DELETE CASCADE;',
    'CREATE FUNCTION public.bump_task_read_acl() RETURNS trigger\n    LANGUAGE plpgsql\n    AS $$\nBEGIN\n    UPDATE task_read_acl SET revision = gen_random_uuid() WHERE singleton;\n    RETURN NULL;\nEND;\n$$;',
    'CREATE FUNCTION public.set_task_comment_updated_at() RETURNS trigger\n    LANGUAGE plpgsql\n    AS $$\nBEGIN\n    NEW.updated_at = CURRENT_TIMESTAMP;\n    RETURN NEW;\nEND;\n$$;',
    'INSERT INTO public.task_read_acl (singleton) VALUES (true) ON CONFLICT (singleton) DO NOTHING;',
    'CREATE TRIGGER bump_task_acl AFTER INSERT OR DELETE OR UPDATE OR TRUNCATE ON public.organization_members FOR EACH STATEMENT EXECUTE FUNCTION public.bump_task_read_acl();',
    'CREATE TRIGGER bump_task_acl AFTER INSERT OR DELETE OR UPDATE OR TRUNCATE ON public.project_members FOR EACH STATEMENT EXECUTE FUNCTION public.bump_task_read_acl();',
    'CREATE TRIGGER bump_task_acl AFTER INSERT OR DELETE OR UPDATE OR TRUNCATE ON public.projects FOR EACH STATEMENT EXECUTE FUNCTION public.bump_task_read_acl();',
    'CREATE TRIGGER trg_task_comments_updated_at BEFORE UPDATE ON public.task_comments FOR EACH ROW EXECUTE FUNCTION public.set_task_comment_updated_at();',
)


def upgrade():
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade():
    raise NotImplementedError("Legacy schema downgrade is disabled to protect existing data.")
