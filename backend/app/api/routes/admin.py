from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import exists, or_, select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import require_role
from app.core.audit import log_event_async
from app.db.engine import get_db
from app.db.models import Alert, Appointment, AuditLog, Message
from app.db.models import Session as DBSession
from app.db.models import User
from app.services.escalation import sse_event_stream, subscribe

router = APIRouter(prefix="/admin", tags=["admin"])


# ── Stats ──────────────────────────────────────────────────────

@router.get("/stats")
async def get_stats(
    _: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(select(
        select(func.count()).where(User.role == "user").scalar_subquery().label("total_users"),
        select(func.count()).where(User.role == "therapist").scalar_subquery().label("total_therapists"),
        select(func.count(DBSession.id)).scalar_subquery().label("total_sessions"),
        (
            select(func.count()).where(Alert.is_acknowledged == False).scalar_subquery()
            + select(func.count()).select_from(DBSession).where(
                or_(
                    DBSession.risk_label.in_(["Anxiety", "Depression"]),
                    DBSession.escalation_level.in_(["High", "Imminent"]),
                ),
                ~exists().where(Alert.session_id == DBSession.id),
            ).scalar_subquery()
        ).label("unacked_alerts"),
        select(func.count()).where(Appointment.status == "pending").scalar_subquery().label("pending_appts"),
        select(func.count()).select_from(DBSession)
            .where(or_(
                DBSession.risk_label.in_(["Anxiety", "Depression"]),
                DBSession.escalation_level.in_(["High", "Imminent"]),
            ))
            .scalar_subquery().label("high_risk"),
    ))).one()
    total_users, total_therapists, total_sessions = row.total_users or 0, row.total_therapists or 0, row.total_sessions or 0
    unacked_alerts, pending_appts, high_risk = row.unacked_alerts or 0, row.pending_appts or 0, row.high_risk or 0

    return {
        "total_users":           total_users,
        "total_therapists":      total_therapists,
        "total_sessions":        total_sessions,
        "unacknowledged_alerts": unacked_alerts,
        "pending_appointments":  pending_appts,
        "high_risk_sessions":    high_risk,
    }


# ── Users ──────────────────────────────────────────────────────

@router.get("/users")
async def list_users(
    _: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).order_by(User.created_at.desc()))
    users  = result.scalars().all()
    return [
        {
            "id":         u.id,
            "email":      u.email,
            "full_name":  u.full_name,
            "role":       u.role,
            "is_active":  u.is_active,
            "created_at": u.created_at.isoformat(),
            "last_login": u.last_login.isoformat() if u.last_login else None,
        }
        for u in users
    ]


class RoleUpdate(BaseModel):
    role: str


@router.patch("/users/{user_id}/role")
async def update_role(
    user_id: str,
    body: RoleUpdate,
    current_user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    if body.role not in ("user", "therapist", "admin"):
        raise HTTPException(status_code=400, detail="Invalid role")
    result = await db.execute(select(User).where(User.id == user_id))
    user   = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    old_role = user.role
    user.role = body.role
    await log_event_async(
        db, "ROLE_CHANGED", current_user.id, current_user.role,
        target_id=user.id, detail={"from": old_role, "to": body.role},
    )
    await db.commit()
    return {"status": "updated", "role": body.role}


@router.patch("/users/{user_id}/toggle")
async def toggle_active(
    user_id: str,
    current_user: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.id == user_id))
    user   = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    user.is_active = not user.is_active
    await log_event_async(
        db, "USER_TOGGLED", current_user.id, current_user.role,
        target_id=user.id, detail={"is_active": user.is_active},
    )
    await db.commit()
    return {"is_active": user.is_active}


# ── Alerts ─────────────────────────────────────────────────────

@router.get("/alerts")
async def list_alerts(
    _: User = Depends(require_role("admin", "therapist")),
    db: AsyncSession = Depends(get_db),
):
    """Return crisis alerts plus high-risk sessions that have no alert yet.

    High-risk sessions are the same sessions counted in admin stats:
    Anxiety/Depression risk labels or High/Imminent escalation. Including
    them here ensures both admin and therapist Alerts tabs show them even
    when the original chat did not create a crisis Alert row.
    """
    result = await db.execute(
        select(Alert, User)
        .outerjoin(User, Alert.user_id == User.id)
        .order_by(Alert.created_at.desc())
        .limit(50)
    )
    rows = result.all()
    alerts = [
        {
            "id":              a.id,
            "session_id":      a.session_id,
            "source":          "alert",
            "user":            {"id": u.id, "name": u.full_name, "email": u.email} if u else None,
            "level":           a.level,
            "message":         a.message,
            "is_acknowledged": a.is_acknowledged,
            "created_at":      a.created_at.isoformat(),
        }
        for a, u in rows
    ]

    session_result = await db.execute(
        select(DBSession, User)
        .join(User, DBSession.user_id == User.id)
        .where(
            or_(
                DBSession.risk_label.in_(["Anxiety", "Depression"]),
                DBSession.escalation_level.in_(["High", "Imminent"]),
            ),
            ~exists().where(Alert.session_id == DBSession.id),
        )
        .order_by(DBSession.created_at.desc())
        .limit(50)
    )
    for session, user in session_result.all():
        level = (
            session.escalation_level
            if session.escalation_level in ("High", "Imminent")
            else session.risk_label
        )
        alerts.append({
            "id":              f"session:{session.id}",
            "session_id":      session.id,
            "source":          "high_risk_session",
            "user":            {"id": user.id, "name": user.full_name, "email": user.email},
            "level":           level,
            "risk_label":      session.risk_label,
            "escalation":      session.escalation_level,
            "message": (
                f"High-risk session detected "
                f"(label={session.risk_label}, escalation={session.escalation_level}, "
                f"confidence={session.risk_confidence:.0%}). Review session {session.id}."
            ),
            "is_acknowledged": False,
            "created_at":      session.created_at.isoformat(),
        })

    alerts.sort(key=lambda item: item["created_at"], reverse=True)
    return alerts[:50]


@router.patch("/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: str,
    current_user: User = Depends(require_role("admin", "therapist")),
    db: AsyncSession = Depends(get_db),
):
    # High-risk sessions without an Alert row use a synthetic session:<id>.
    # Acknowledging one materialises a real acknowledged Alert so it does
    # not reappear as an unacknowledged synthetic alert.
    if alert_id.startswith("session:"):
        session_id = alert_id.removeprefix("session:")
        session = (await db.execute(
            select(DBSession).where(DBSession.id == session_id)
        )).scalar_one_or_none()
        if not session:
            raise HTTPException(status_code=404, detail="Alert not found")
        alert = (await db.execute(
            select(Alert).where(Alert.session_id == session.id)
        )).scalar_one_or_none()
        if not alert:
            level = (
                session.escalation_level
                if session.escalation_level in ("High", "Imminent")
                else session.risk_label
            )
            alert = Alert(
                user_id=session.user_id,
                session_id=session.id,
                level=level,
                message=(
                    f"High-risk session detected "
                    f"(label={session.risk_label}, escalation={session.escalation_level}, "
                    f"confidence={session.risk_confidence:.0%}). Review session {session.id}."
                ),
            )
            db.add(alert)
            await db.flush()
    else:
        result = await db.execute(select(Alert).where(Alert.id == alert_id))
        alert  = result.scalar_one_or_none()
        if not alert:
            raise HTTPException(status_code=404, detail="Alert not found")
    alert.is_acknowledged = True
    alert.acknowledged_by = current_user.id
    await log_event_async(
        db, "ALERT_ACKNOWLEDGED", current_user.id, current_user.role,
        target_id=alert.id, detail={"level": alert.level},
    )
    await db.commit()
    return {"status": "acknowledged"}


@router.get("/alerts/stream")
async def stream_alerts(
    _: User = Depends(require_role("admin", "therapist")),
):
    """Real-time Server-Sent Events stream for crisis alerts."""
    q = subscribe()
    return StreamingResponse(
        sse_event_stream(q),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/audit-logs")
async def list_audit_logs(
    limit: int = 100,
    _: User = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    safe_limit = max(1, min(limit, 500))
    rows = (await db.execute(
        select(AuditLog).order_by(AuditLog.ts.desc()).limit(safe_limit)
    )).scalars().all()
    return [
        {
            "id": r.id,
            "ts": r.ts.isoformat(),
            "action": r.action,
            "user_id": r.user_id,
            "role": r.role,
            "target_id": r.target_id,
            "detail": r.detail,
        }
        for r in rows
    ]


# ── Patients (for therapist view) ──────────────────────────────

@router.get("/patients")
async def get_patients(
    _: User = Depends(require_role("admin", "therapist")),
    db: AsyncSession = Depends(get_db),
):
    users = (await db.execute(
        select(User).where(User.role == "user", User.is_active == True)
    )).scalars().all()
    if not users:
        return []

    user_ids = [u.id for u in users]

    # Single query for message counts per user
    msg_counts_rows = (await db.execute(
        select(DBSession.user_id, func.count(Message.id))
        .join(Message, Message.session_id == DBSession.id)
        .where(DBSession.user_id.in_(user_ids))
        .group_by(DBSession.user_id)
    )).all()
    msg_counts = {uid: count for uid, count in msg_counts_rows}

    # Single query for latest session per user
    latest_subq = (
        select(
            DBSession.user_id,
            func.max(DBSession.created_at).label("max_created"),
        )
        .where(DBSession.user_id.in_(user_ids))
        .group_by(DBSession.user_id)
        .subquery()
    )
    latest_rows = (await db.execute(
        select(DBSession).join(
            latest_subq,
            (DBSession.user_id == latest_subq.c.user_id)
            & (DBSession.created_at == latest_subq.c.max_created),
        )
    )).scalars().all()
    latest_by_user = {s.user_id: s for s in latest_rows}

    return [
        {
            "id":                        u.id,
            "full_name":                 u.full_name,
            "email":                     u.email,
            "created_at":                u.created_at.isoformat(),
            "last_login":                u.last_login.isoformat() if u.last_login else None,
            "risk_label":                latest_by_user[u.id].risk_label if u.id in latest_by_user else "Neutral",
            "escalation":                latest_by_user[u.id].escalation_level if u.id in latest_by_user else "Low",
            "msg_count":                 msg_counts.get(u.id, 0),
            "intake_completed":          u.intake_completed,
            "intake_primary_concerns":   u.intake_primary_concerns or [],
            "intake_share_with_doctor":  u.intake_share_with_doctor,
            "intake_share_sessions":     u.intake_share_sessions,
            "intake_share_risk_scores":  u.intake_share_risk_scores,
            "intake_describe_situation": u.intake_describe_situation if u.intake_share_with_doctor else None,
        }
        for u in users
    ]