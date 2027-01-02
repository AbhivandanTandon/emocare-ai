from typing import List, Optional

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, field_validator, model_validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import COOKIE_NAME, get_current_user
from app.core.audit import log_event_async
from app.core.security import decrypt_message
from app.db.engine import get_db
from app.db.models import Alert, Appointment, Message, Session as DBSession, User
from app.services.storage import delete_audio

router = APIRouter(prefix="/users", tags=["users"])


class IntakeFormIn(BaseModel):
    age: str
    gender: str
    occupation: str
    emergency_contact: Optional[str] = None
    primary_concerns: List[str]
    describe_situation: str
    history_items: List[str]
    previous_therapy: Optional[str] = None
    share_with_doctor: bool = True
    share_sessions: bool = True
    share_audio: bool = False
    share_risk_scores: bool = True
    consent_research: bool = False
    consent_treatment: bool
    consent_data: bool
    additional_notes: Optional[str] = None

    @field_validator("age", "gender", "occupation", "describe_situation")
    @classmethod
    def required_text_not_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("This field is required and cannot be empty.")
        return value.strip()

    @field_validator("primary_concerns", "history_items")
    @classmethod
    def required_list_not_empty(cls, value: List[str]) -> List[str]:
        cleaned = [item.strip() for item in value if item and item.strip()]
        if not cleaned:
            raise ValueError("Select at least one option.")
        return cleaned

    @model_validator(mode="after")
    def required_consents_accepted(self):
        if not self.consent_treatment or not self.consent_data:
            raise ValueError("Required consents must be accepted.")
        return self


@router.post("/intake")
async def submit_intake(
    body: IntakeFormIn,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    current_user.intake_age                = body.age  # type: ignore
    current_user.intake_gender             = body.gender  # type: ignore
    current_user.intake_occupation         = body.occupation  # type: ignore
    current_user.intake_emergency_contact  = body.emergency_contact  # type: ignore
    current_user.intake_primary_concerns   = body.primary_concerns  # type: ignore
    current_user.intake_describe_situation = body.describe_situation  # type: ignore
    current_user.intake_history_items      = body.history_items  # type: ignore
    current_user.intake_previous_therapy   = body.previous_therapy  # type: ignore
    current_user.intake_share_with_doctor  = body.share_with_doctor  # type: ignore
    current_user.intake_share_sessions     = body.share_sessions  # type: ignore
    current_user.intake_share_audio        = body.share_audio  # type: ignore
    current_user.intake_share_risk_scores  = body.share_risk_scores  # type: ignore
    current_user.intake_consent_research   = body.consent_research  # type: ignore
    current_user.intake_additional_notes   = body.additional_notes  # type: ignore
    current_user.intake_completed          = True
    current_user.consent_model             = body.consent_treatment
    current_user.consent_therapist         = body.share_with_doctor
    await log_event_async(db, "INTAKE_SUBMITTED", current_user.id, current_user.role)
    await db.commit()
    return {"status": "submitted"}


@router.get("/export")
async def export_my_data(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """DPDP/GDPR data portability export for the authenticated user."""
    sessions = (await db.execute(
        select(DBSession)
        .where(DBSession.user_id == current_user.id)
        .order_by(DBSession.created_at)
    )).scalars().all()

    session_ids = [s.id for s in sessions]
    messages_by_session: dict[str, list[dict]] = {sid: [] for sid in session_ids}
    if session_ids:
        msgs = (await db.execute(
            select(Message)
            .where(Message.session_id.in_(session_ids))
            .order_by(Message.created_at)
        )).scalars().all()
        for m in msgs:
            try:
                content = decrypt_message(m.encrypted_content, current_user.id)
            except Exception:
                content = "[decryption error]"
            messages_by_session[m.session_id].append({
                "id": m.id,
                "role": m.role,
                "content": content,
                "has_audio": m.has_audio,
                "created_at": m.created_at.isoformat(),
                "prediction": m.prediction_json,
            })

    appts = (await db.execute(
        select(Appointment)
        .where(Appointment.user_id == current_user.id)
        .order_by(Appointment.scheduled_at)
    )).scalars().all()

    await log_event_async(db, "DATA_EXPORT", current_user.id, current_user.role)
    await db.commit()

    return {
        "profile": {
            "id": current_user.id,
            "email": current_user.email,
            "full_name": current_user.full_name,
            "role": current_user.role,
            "created_at": current_user.created_at.isoformat(),
            "consent_model": current_user.consent_model,
            "consent_therapist": current_user.consent_therapist,
            "intake": {
                "completed": current_user.intake_completed,
                "age": current_user.intake_age,
                "gender": current_user.intake_gender,
                "occupation": current_user.intake_occupation,
                "primary_concerns": current_user.intake_primary_concerns,
                "describe_situation": current_user.intake_describe_situation,
                "history_items": current_user.intake_history_items,
                "previous_therapy": current_user.intake_previous_therapy,
                "additional_notes": current_user.intake_additional_notes,
            },
        },
        "sessions": [
            {
                "id": s.id,
                "created_at": s.created_at.isoformat(),
                "risk_label": s.risk_label,
                "escalation_level": s.escalation_level,
                "messages": messages_by_session[s.id],
            }
            for s in sessions
        ],
        "appointments": [
            {
                "id": a.id,
                "scheduled_at": a.scheduled_at.isoformat(),
                "status": a.status,
                "notes": a.notes,
            }
            for a in appts
        ],
    }


@router.get("/me")
async def get_my_account(current_user: User = Depends(get_current_user)):
    """Return the signed-in user's profile.

    The frontend normally uses /api/auth/me, but supporting GET here too
    prevents a confusing 405 when /api/users/me is opened directly.
    """
    return {
        "user_id": current_user.id,
        "email": current_user.email,
        "full_name": current_user.full_name,
        "role": current_user.role,
        "intake_completed": current_user.intake_completed,
    }


@router.delete("/me")
async def delete_my_account(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """DPDP/GDPR Right to Erasure: permanently delete user data and external audio."""
    user_id = current_user.id
    user_role = current_user.role

    session_ids = (await db.execute(
        select(DBSession.id).where(DBSession.user_id == user_id)
    )).scalars().all()

    obj_keys: list[str] = []
    if session_ids:
        obj_keys = list((await db.execute(
            select(Message.audio_object_key).where(
                Message.session_id.in_(session_ids),
                Message.audio_object_key.is_not(None),
            )
        )).scalars().all())
        await db.execute(delete(Message).where(Message.session_id.in_(session_ids)))

    await db.execute(delete(DBSession).where(DBSession.user_id == user_id))
    await db.execute(delete(Alert).where(Alert.user_id == user_id))
    await db.execute(delete(Appointment).where(Appointment.user_id == user_id))
    await db.delete(current_user)
    await log_event_async(db, "ACCOUNT_DELETED", user_id=None, role=user_role, target_id=user_id)
    await db.commit()

    for key in obj_keys:
        await delete_audio(key)

    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"status": "deleted"}
