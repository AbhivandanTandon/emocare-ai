"""Add durable audit_logs table.

Revision ID: 0002_audit_logs
Revises: 0001_initial_schema
Create Date: 2026-12-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_audit_logs"
down_revision: Union[str, None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("ts", sa.DateTime(timezone=True)),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("user_id", sa.String(36), nullable=True),
        sa.Column("role", sa.String(20), nullable=True),
        sa.Column("target_id", sa.String(36), nullable=True),
        sa.Column("ip", sa.String(50), nullable=True),
        sa.Column("detail", sa.JSON()),
    )
    op.create_index("ix_audit_logs_ts", "audit_logs", ["ts"])
    op.create_index("ix_audit_logs_action_ts", "audit_logs", ["action", "ts"])


def downgrade() -> None:
    op.drop_table("audit_logs")
