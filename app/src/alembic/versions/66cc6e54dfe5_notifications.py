"""notifications

Revision ID: 66cc6e54dfe5
Revises: a94b254ea65d
Create Date: 2026-12-20 18:22:54.386174

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '66cc6e54dfe5'
down_revision: Union[str, Sequence[str], None] = 'a94b254ea65d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
