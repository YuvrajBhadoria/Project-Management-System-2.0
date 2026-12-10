CREATE TABLE task_activity_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    task_id UUID NOT NULL
        REFERENCES task_model(id)
        ON DELETE CASCADE,

    actor_id UUID
        REFERENCES users(id)
        ON DELETE SET NULL,

    event_type VARCHAR(100) NOT NULL,

    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,

    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT chk_event_type_not_empty
        CHECK (LENGTH(TRIM(event_type)) > 0)
);


-- Fetch activity logs for a task, newest first
CREATE INDEX idx_task_activity_logs_task_created
ON task_activity_logs (task_id, created_at DESC);


-- Find activities performed by a particular user
CREATE INDEX idx_task_activity_logs_actor
ON task_activity_logs (actor_id);