"""Add encrypted chat title to sessions.

Revision ID: 0004_session_title
Revises: 0003_webhook_outbox
Create Date: 2027-01-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_session_title"
down_revision: Union[str, None] = "0003_webhook_outbox"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("title_encrypted", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("sessions", "title_encrypted")
