-- Migration: create task_comments
-- Assumes the task table is named task_model and the user table is named users.
-- If your actual task table is named tasks, change task_model(id) below to tasks(id).

CREATE TABLE task_comments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    task_id UUID NOT NULL
        REFERENCES task_model(id)
        ON DELETE CASCADE,

    user_id UUID NOT NULL
        REFERENCES users(id)
        ON DELETE RESTRICT,

    content TEXT NOT NULL,

    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,

    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Supports fetching a task's comments in chronological order.
CREATE INDEX idx_task_comments_task_created_at
    ON task_comments (task_id, created_at);

-- Keep updated_at current whenever a comment is edited.
CREATE OR REPLACE FUNCTION set_task_comment_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = CURRENT_TIMESTAMP;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_task_comments_updated_at
BEFORE UPDATE ON task_comments
FOR EACH ROW
EXECUTE FUNCTION set_task_comment_updated_at();