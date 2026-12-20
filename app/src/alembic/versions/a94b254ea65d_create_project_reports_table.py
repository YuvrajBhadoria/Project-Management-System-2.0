"""create project_reports table

Revision ID: d4ff2b5a7e84
Revises: 7149bcd83c45
Create Date: 2026-12-20 12:59:09.390152

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd4ff2b5a7e84'
down_revision: Union[str, Sequence[str], None] = '7149bcd83c45'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


from alembic import op

revision = "a94b254ea65d"
down_revision = "7149bcd83c45"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TYPE report_status AS ENUM (
            'pending',
            'processing',
            'completed',
            'failed'
        );

        CREATE TABLE project_reports (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

            project_id UUID NOT NULL
                REFERENCES projects(id) ON DELETE CASCADE,

            requested_by UUID NOT NULL
                REFERENCES users(id),

            status report_status NOT NULL DEFAULT 'pending',

            result JSONB,
            error_message TEXT,

            created_at TIMESTAMPTZ NOT NULL
                DEFAULT CURRENT_TIMESTAMP,

            completed_at TIMESTAMPTZ
        );

        CREATE INDEX idx_project_reports_project_created
        ON project_reports(project_id, created_at DESC);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE project_reports;")
    op.execute("DROP TYPE report_status;")