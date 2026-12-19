BEGIN;

CREATE TABLE IF NOT EXISTS task_read_acl (
    singleton boolean PRIMARY KEY CHECK (singleton),
    revision uuid NOT NULL DEFAULT gen_random_uuid()
);

INSERT INTO task_read_acl (singleton) VALUES (true)
ON CONFLICT (singleton) DO NOTHING;

CREATE OR REPLACE FUNCTION bump_task_read_acl()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE task_read_acl SET revision = gen_random_uuid() WHERE singleton;
    RETURN NULL;
END;
$$;

DO $$
DECLARE
    target text;
BEGIN
    FOREACH target IN ARRAY ARRAY['projects', 'project_members', 'organization_members']
    LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS bump_task_acl ON %I', target);
        EXECUTE format(
            'CREATE TRIGGER bump_task_acl AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
             ON %I FOR EACH STATEMENT EXECUTE FUNCTION bump_task_read_acl()', target
        );
    END LOOP;
END;
$$;

COMMIT;