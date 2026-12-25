"""Restore notifications table.

Revision ID: cd359a3cd441
Revises: 03a0b0000003
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "cd359a3cd441"
down_revision: Union[str, Sequence[str], None] = "03a0b0000003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


notification_type = postgresql.ENUM(
    "overdue",
    "deadline",
    name="notification_type",
    schema="public",
    create_type=False,
)


def upgrade() -> None:

    bind = op.get_bind()

    # Create ENUM if it does not already exist.
    notification_type.create(bind, checkfirst=True)

    # Existing local databases may already have this table.
    inspector = sa.inspect(bind)

    if inspector.has_table("notifications", schema="public"):
        return

    op.create_table(
        "notifications",

        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),

        sa.Column(
            "task_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),

        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),

        sa.Column(
            "notification_type",
            notification_type,
            nullable=False,
        ),

        sa.Column(
            "notification_date",
            sa.Date(),
            server_default=sa.text("CURRENT_DATE"),
            nullable=False,
        ),

        sa.Column(
            "message",
            sa.Text(),
            nullable=False,
        ),

        sa.Column(
            "is_read",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),

        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),

        sa.PrimaryKeyConstraint(
            "id",
            name="notifications_pkey",
        ),

        sa.ForeignKeyConstraint(
            ["task_id"],
            ["public.task_model.id"],
            name="notifications_task_id_fkey",
            ondelete="CASCADE",
        ),

        sa.ForeignKeyConstraint(
            ["user_id"],
            ["public.users.id"],
            name="notifications_user_id_fkey",
            ondelete="CASCADE",
        ),

        sa.UniqueConstraint(
            "task_id",
            "user_id",
            "notification_type",
            "notification_date",
            name="unique_daily_notification",
        ),

        schema="public",
    )

    op.create_index(
        "idx_notifications_unread",
        "notifications",
        ["user_id"],
        unique=False,
        schema="public",
        postgresql_where=sa.text("is_read = false"),
    )

    op.create_index(
        "idx_notifications_user_created",
        "notifications",
        ["user_id", sa.text("created_at DESC")],
        unique=False,
        schema="public",
    )


def downgrade() -> None:
    raise RuntimeError(
        "Automatic downgrade disabled for this corrective "
        "migration to protect existing notification data."
    )