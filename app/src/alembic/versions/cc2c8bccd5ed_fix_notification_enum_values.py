from alembic import op
import sqlalchemy as sa


revision = "cc2c8bccd5ed"
down_revision = "cd359a3cd441"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TYPE public.notification_type
        ADD VALUE IF NOT EXISTS 'overdue';
    """)

    op.execute("""
        ALTER TYPE public.notification_type
        ADD VALUE IF NOT EXISTS 'deadline';
    """)


def downgrade() -> None:
    raise RuntimeError(
        "Automatic removal of notification ENUM values "
        "is not supported."
    )