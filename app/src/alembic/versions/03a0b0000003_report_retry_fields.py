"""Reconcile report retry fields from the original schema."""

from alembic import op

revision = "03a0b0000003"
down_revision = "66cc6e54dfe5"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE public.project_reports
            ADD COLUMN IF NOT EXISTS attempts integer DEFAULT 0 NOT NULL,
            ADD COLUMN IF NOT EXISTS processing_started_at timestamptz,
            ADD COLUMN IF NOT EXISTS next_attempt_at timestamptz
    """)


def downgrade():
    raise NotImplementedError("Retry metadata downgrade is disabled to protect existing data.")
