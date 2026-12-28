"""Initial schema with composite indexes and object-storage audio metadata.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("role", sa.Enum("user", "therapist", "admin", name="user_role"), server_default="user"),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true")),
        sa.Column("consent_model", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("consent_therapist", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("last_login", sa.DateTime(timezone=True), nullable=True),
        sa.Column("intake_age", sa.String(10), nullable=True),
        sa.Column("intake_gender", sa.String(50), nullable=True),
        sa.Column("intake_occupation", sa.String(200), nullable=True),
        sa.Column("intake_emergency_contact", sa.String(300), nullable=True),
        sa.Column("intake_primary_concerns", sa.JSON()),
        sa.Column("intake_describe_situation", sa.Text(), nullable=True),
        sa.Column("intake_history_items", sa.JSON()),
        sa.Column("intake_previous_therapy", sa.Text(), nullable=True),
        sa.Column("intake_share_with_doctor", sa.Boolean(), server_default=sa.text("true")),
        sa.Column("intake_share_sessions", sa.Boolean(), server_default=sa.text("true")),
        sa.Column("intake_share_audio", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("intake_share_risk_scores", sa.Boolean(), server_default=sa.text("true")),
        sa.Column("intake_consent_research", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("intake_additional_notes", sa.Text(), nullable=True),
        sa.Column("intake_completed", sa.Boolean(), server_default=sa.text("false")),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    op.create_table(
        "sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("escalation_level", sa.String(20), server_default="Low"),
        sa.Column("risk_label", sa.String(30), server_default="Neutral"),
        sa.Column("risk_confidence", sa.Float(), server_default="0.0"),
        sa.Column("is_escalated", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("assigned_therapist_id", sa.String(36), nullable=True),
        sa.Column("artifact_json", sa.JSON()),
        sa.Column("shap_json", sa.JSON()),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_index("ix_sessions_user_created", "sessions", ["user_id", "created_at"])

    op.create_table(
        "messages",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("session_id", sa.String(36), sa.ForeignKey("sessions.id"), nullable=False),
        sa.Column("role", sa.Enum("user", "assistant", name="msg_role"), nullable=False),
        sa.Column("encrypted_content", sa.Text(), nullable=False),
        sa.Column("has_audio", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("audio_data", sa.Text(), nullable=True),
        sa.Column("audio_object_key", sa.String(512), nullable=True),
        sa.Column("audio_mime_type", sa.String(100), nullable=True),
        sa.Column("prediction_json", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_messages_session_id", "messages", ["session_id"])
    op.create_index("ix_messages_session_created", "messages", ["session_id", "created_at"])

    op.create_table(
        "alerts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("session_id", sa.String(36), nullable=True),
        sa.Column("level", sa.String(20), server_default="High"),
        sa.Column("message", sa.Text()),
        sa.Column("is_acknowledged", sa.Boolean(), server_default=sa.text("false")),
        sa.Column("acknowledged_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_alerts_user_id", "alerts", ["user_id"])
    op.create_index("ix_alerts_ack_created", "alerts", ["is_acknowledged", "created_at"])

    op.create_table(
        "appointments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("therapist_id", sa.String(36), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True)),
        sa.Column(
            "status",
            sa.Enum("pending", "confirmed", "completed", "cancelled", name="appt_status"),
            server_default="pending",
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("scheduled_display", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_appointments_user_id", "appointments", ["user_id"])
    op.create_index("ix_appointments_therapist_sched", "appointments", ["therapist_id", "scheduled_at"])
    op.create_index("ix_appointments_user_sched", "appointments", ["user_id", "scheduled_at"])


def downgrade() -> None:
    op.drop_table("appointments")
    op.drop_table("alerts")
    op.drop_table("messages")
    op.drop_table("sessions")
    op.drop_table("users")
    sa.Enum(name="appt_status").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="msg_role").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="user_role").drop(op.get_bind(), checkfirst=True)
