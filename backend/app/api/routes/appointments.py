import secrets
import uuid
from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import get_current_user, require_role
from app.core.config import settings
from app.core.email import (
    send_appointment_cancelled_email,
    send_appointment_confirmed_email,
    send_appointment_request_email,
    send_new_appointment_notification,
    send_thank_you_email,
)
from app.db.engine import get_db
from app.db.models import Appointment, User

router = APIRouter(prefix="/appointments", tags=["appointments"])

AppointmentStatus = Literal["pending", "confirmed", "completed", "cancelled"]

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "pending":   {"pending", "confirmed", "cancelled"},
    "confirmed": {"confirmed", "completed", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}


def validate_transition(current_status: str, new_status: str) -> bool:
    return new_status in ALLOWED_TRANSITIONS.get(current_status, set())


def _build_meeting_link() -> str:
    """
    Build a meeting link from MEETING_BASE_URL (e.g. a real LiveKit/Daily/Jitsi host).
    When unset, returns an empty string so we never fabricate a fake Google Meet URL.
    """
    base = settings.MEETING_BASE_URL.rstrip("/")
    if not base:
        return ""
    return f"{base}/{secrets.token_urlsafe(12)}"


class AppointmentIn(BaseModel):
    scheduled_at: str

    @field_validator("scheduled_at")
    @classmethod
    def scheduled_at_not_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("Preferred date and time is required.")
        return value.strip()
    notes: Optional[str] = ""
    doctor_id: Optional[str] = None


class AppointmentUpdate(BaseModel):
    status: AppointmentStatus
    doctor_id: Optional[str] = None
    notes: Optional[str] = None
    cancel_reason: Optional[str] = None


# ── User: request ──────────────────────────────────────────────

@router.post("")
async def request_appointment(
    body: AppointmentIn,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        dt = datetime.fromisoformat(body.scheduled_at)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid ISO datetime format.") from exc

    scheduled_str = dt.strftime("%B %d, %Y at %I:%M %p")

    doctor_name = "To be assigned"
    dr = None
    if body.doctor_id:
        dr = (await db.execute(
            select(User).where(
                User.id == body.doctor_id,
                User.role == "therapist",
                User.is_active == True,
            )
        )).scalar_one_or_none()
        if not dr:
            raise HTTPException(status_code=404, detail="Selected therapist not found.")
        doctor_name = dr.full_name

    appt = Appointment(
        id=str(uuid.uuid4()),
        user_id=current_user.id,
        therapist_id=dr.id if dr else None,
        scheduled_at=dt,
        scheduled_display=scheduled_str,
        status="pending",
        notes=body.notes,
    )
    db.add(appt)
    await db.commit()
    await db.refresh(appt)

    background_tasks.add_task(
        send_appointment_request_email,
        to=current_user.email,
        user_name=current_user.full_name,
        doctor_name=doctor_name,
        scheduled_at=scheduled_str,
        notes=body.notes or "",
    )

    admin_email = settings.ADMIN_NOTIFICATION_EMAIL or settings.MAIL_USERNAME
    if admin_email:
        background_tasks.add_task(
            send_new_appointment_notification,
            to=admin_email,
            role="admin",
            user_name=current_user.full_name,
            doctor_name=doctor_name,
            scheduled_at=scheduled_str,
            notes=body.notes or "",
        )

    if dr:
        background_tasks.add_task(
            send_new_appointment_notification,
            to=dr.email,
            role="therapist",
            user_name=current_user.full_name,
            doctor_name=doctor_name,
            scheduled_at=scheduled_str,
            notes=body.notes or "",
        )

    return {"id": appt.id, "status": "pending"}


# ── Admin: all appointments (no N+1) ───────────────────────────

@router.get("/all")
async def all_appointments(
    _: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    appts = (await db.execute(
        select(Appointment).order_by(Appointment.scheduled_at.desc())
    )).scalars().all()
    if not appts:
        return []

    user_ids = {a.user_id for a in appts if a.user_id} | {a.therapist_id for a in appts if a.therapist_id}
    users = (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()
    user_map = {u.id: u for u in users}

    out = []
    for a in appts:
        u = user_map.get(a.user_id)
        dr = user_map.get(a.therapist_id) if a.therapist_id else None
        out.append({
            "id":           a.id,
            "user":         {"id": u.id, "name": u.full_name, "email": u.email} if u else None,
            "doctor":       {"id": dr.id, "name": dr.full_name} if dr else None,
            "scheduled_at": a.scheduled_at.isoformat(),
            "status":       a.status,
            "notes":        a.notes,
            "created_at":   a.created_at.isoformat(),
        })
    return out


# ── Doctor: own appointments (no N+1) ──────────────────────────

@router.get("/doctor")
async def doctor_appointments(
    current_user: User = Depends(require_role("therapist", "admin")),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(
        select(Appointment, User)
        .outerjoin(User, Appointment.user_id == User.id)
        .where(Appointment.therapist_id == current_user.id)
        .order_by(Appointment.scheduled_at)
    )).all()
    return [
        {
            "id":           a.id,
            "user":         {"id": u.id, "name": u.full_name, "email": u.email} if u else None,
            "scheduled_at": a.scheduled_at.isoformat(),
            "status":       a.status,
            "notes":        a.notes,
            "created_at":   a.created_at.isoformat(),
        }
        for a, u in rows
    ]


# ── Admin: update (assign doctor, confirm, cancel) ─────────────

@router.patch("/{appointment_id}")
async def update_appointment(
    appointment_id: str,
    body: AppointmentUpdate,
    background_tasks: BackgroundTasks,
    _: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    appt = (await db.execute(
        select(Appointment).where(Appointment.id == appointment_id)
    )).scalar_one_or_none()
    if not appt:
        raise HTTPException(status_code=404, detail="Appointment not found")

    if not validate_transition(appt.status, body.status):
        raise HTTPException(
            status_code=409,
            detail=f"Cannot transition appointment from '{appt.status}' to '{body.status}'.",
        )

    if body.doctor_id:
        dr_check = (await db.execute(
            select(User).where(User.id == body.doctor_id, User.role == "therapist")
        )).scalar_one_or_none()
        if not dr_check:
            raise HTTPException(status_code=404, detail="Therapist not found")
        appt.therapist_id = dr_check.id

    if body.notes is not None:
        appt.notes = body.notes
    appt.status = body.status
    await db.commit()
    await db.refresh(appt)

    u = (await db.execute(select(User).where(User.id == appt.user_id))).scalar_one_or_none()
    doctor_name = "Your assigned doctor"
    dr = None
    if appt.therapist_id:
        dr = (await db.execute(select(User).where(User.id == appt.therapist_id))).scalar_one_or_none()
        if dr:
            doctor_name = dr.full_name

    scheduled_str = appt.scheduled_display or appt.scheduled_at.strftime("%B %d, %Y at %I:%M %p")

    if u:
        if body.status == "confirmed":
            meeting_link = _build_meeting_link()
            background_tasks.add_task(
                send_appointment_confirmed_email,
                to=u.email,
                user_name=u.full_name,
                doctor_name=doctor_name,
                scheduled_at=scheduled_str,
                meeting_link=meeting_link,
            )
            if dr:
                background_tasks.add_task(
                    send_appointment_confirmed_email,
                    to=dr.email,
                    user_name=u.full_name,
                    doctor_name=doctor_name,
                    scheduled_at=scheduled_str,
                    meeting_link=meeting_link,
                )

        elif body.status == "cancelled":
            background_tasks.add_task(
                send_appointment_cancelled_email,
                to=u.email,
                user_name=u.full_name,
                scheduled_at=scheduled_str,
                reason=body.cancel_reason or "",
            )

        elif body.status == "completed":
            background_tasks.add_task(
                send_thank_you_email,
                to=u.email,
                user_name=u.full_name,
            )

    return {"status": appt.status, "id": appt.id}


# ── List doctors (for booking form) ───────────────────────────

@router.get("/doctors")
async def list_doctors(
    _: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    doctors = (await db.execute(
        select(User).where(User.role == "therapist", User.is_active == True)
    )).scalars().all()
    return [{"id": d.id, "name": d.full_name, "email": d.email} for d in doctors]
