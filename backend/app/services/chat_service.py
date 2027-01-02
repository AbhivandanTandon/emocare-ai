import asyncio
import uuid
from typing import Optional

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.groq import generate_response
from app.core.security import decrypt_message, encrypt_message
from app.db.models import Alert, Message, Session as DBSession, WebhookOutbox
from app.ml.fusion import fuse
from app.services.chat_titles import make_chat_title
from app.services.escalation import process_pending_outbox, publish_alert


async def _ml_post(path: str, payload: dict):
    base = settings.ML_SERVICE_URL.rstrip("/")
    headers = {"X-ML-API-Key": settings.ML_SERVICE_API_KEY} if settings.ML_SERVICE_API_KEY else {}
    async with httpx.AsyncClient(timeout=settings.ML_SERVICE_TIMEOUT_SECONDS) as client:
        resp = await client.post(f"{base}{path}", json=payload, headers=headers)
        resp.raise_for_status()
        return resp.json()


async def get_or_create_session(
    db: AsyncSession,
    user_id: str,
    existing_session_id: Optional[str] = None,
) -> DBSession:
    if existing_session_id:
        result = await db.execute(
            select(DBSession).where(
                DBSession.id == existing_session_id,
                DBSession.user_id == user_id,
            )
        )
        session = result.scalar_one_or_none()
        if session:
            return session

    session = DBSession(id=str(uuid.uuid4()), user_id=user_id)
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


async def _load_conversation_history(
    db: AsyncSession,
    session_id: Optional[str],
    user_id: str,
    limit: int = 8,
) -> list[dict]:
    if not session_id:
        return []
    session_check = await db.execute(
        select(DBSession.id).where(
            DBSession.id == session_id,
            DBSession.user_id == user_id,
        )
    )
    if not session_check.scalar_one_or_none():
        return []
    result = await db.execute(
        select(Message)
        .where(Message.session_id == session_id)
        .order_by(Message.created_at.desc())
        .limit(limit)
    )
    rows = list(reversed(result.scalars().all()))
    history = []
    for m in rows:
        try:
            content = decrypt_message(m.encrypted_content, user_id)
        except Exception:
            continue
        history.append({"role": m.role, "content": content})
    return history


async def process_message(
    db: AsyncSession,
    user_id: str,
    text: str,
    audio_array=None,
    audio_result: Optional[dict] = None,
    has_audio: Optional[bool] = None,
    transcript: Optional[str] = None,
    existing_session_id: Optional[str] = None,
    encrypted_audio: Optional[str] = None,
    audio_object_key: Optional[str] = None,
    audio_mime_type: Optional[str] = None,
    user_message_id: Optional[str] = None,
) -> dict:
    conversation_history = await _load_conversation_history(db, existing_session_id, user_id)

    use_remote_ml = bool(settings.ML_SERVICE_URL)
    msg_has_audio = bool(has_audio) if has_audio is not None else (audio_array is not None)

    # ── Text inference ─────────────────────────────────────────
    if use_remote_ml:
        text_result = await _ml_post("/v1/infer/text", {"text": text})
    else:
        from app.ml.text_inference import run_text_inference
        text_result = await asyncio.to_thread(run_text_inference, text)

    # ── Audio inference ────────────────────────────────────────
    if audio_result is None:
        if audio_array is not None:
            if use_remote_ml:
                audio_result = await _ml_post("/v1/infer/audio", {"samples": audio_array.tolist()})
            else:
                from app.ml.audio_inference import run_audio_inference
                audio_result = await asyncio.to_thread(run_audio_inference, audio_array)
        else:
            audio_result = {
                "label":         "Neutral",
                "index":         0,
                "probabilities": {"Neutral": 0.8, "Anxiety": 0.1, "Depression": 0.1},
                "confidence":    0.8,
            }

    # ── Fuse both modalities + XAI + RAG ───────────────────────
    fusion = fuse(text_result, audio_result, text)
    # SHAP is intentionally lazy: it requires a second RoBERTa
    # forward/backward pass, so the frontend requests it only when the
    # explainability panel is opened.
    shap_data = None
    if use_remote_ml:
        kb_docs = await _ml_post("/v1/rag/query", {"query": text, "top_k": 3})
    else:
        from app.ml.rag import query_kb
        kb_docs = await asyncio.to_thread(query_kb, text, 3)

    # ── Generate response with AsyncGroq + RAG fallback ────────
    response_text, used_groq = await generate_response(
        user_text=text,
        fusion_result=fusion,
        kb_docs=kb_docs,
        conversation_history=conversation_history,
        transcript=transcript,
    )

    # ── Persist session + messages (+ durable Alert & Outbox) ──
    session = await get_or_create_session(db, user_id, existing_session_id)

    # Title a new chat from its first message. For audio-only chats, `text`
    # is already the Whisper transcript at this point.
    chat_title = None
    if getattr(session, "title_encrypted", None):
        try:
            chat_title = decrypt_message(session.title_encrypted, user_id)
        except Exception:
            chat_title = None
    if not chat_title and not conversation_history:
        chat_title = make_chat_title(text, has_audio=msg_has_audio)
        session.title_encrypted = encrypt_message(chat_title, user_id)

    session.escalation_level = fusion["clinical"]["escalation_level"]
    session.risk_label       = fusion["label"]
    session.risk_confidence  = fusion["confidence"]
    session.artifact_json    = {
        "text_model":   text_result,
        "audio_model":  audio_result,
        "fusion":       fusion,
        "kb_docs_used": [d["id"] for d in kb_docs],
        "transcript":   transcript,
    }
    session.shap_json = shap_data

    user_msg = Message(
        id=user_message_id or str(uuid.uuid4()),
        session_id=session.id,
        role="user",
        encrypted_content=encrypt_message(text, user_id),
        has_audio=msg_has_audio,
        prediction_json=fusion,
        audio_data=encrypted_audio,
        audio_object_key=audio_object_key,
        audio_mime_type=audio_mime_type,
    )
    db.add(user_msg)

    assistant_msg = Message(
        id=str(uuid.uuid4()),
        session_id=session.id,
        role="assistant",
        encrypted_content=encrypt_message(response_text, user_id),
        prediction_json={},
    )
    db.add(assistant_msg)

    escalation = fusion["clinical"]["escalation_level"]
    alert = None
    alert_payload = None
    if escalation in ("High", "Imminent"):
        alert = Alert(
            id=str(uuid.uuid4()),
            user_id=user_id,
            session_id=session.id,
            level=escalation,
            message=(
                f"{escalation} risk detected "
                f"(label={fusion['label']}, confidence={fusion['confidence']:.0%}). "
                f"Review session {session.id}."
            ),
        )
        db.add(alert)
        await db.flush()

        alert_payload = {
            "id": alert.id,
            "session_id": session.id,
            "level": escalation,
            "risk_label": fusion["label"],
            "confidence": round(fusion["confidence"], 4),
            "message": alert.message,
            "is_acknowledged": False,
            "created_at": alert.created_at.isoformat() if alert.created_at else None,
        }
        if settings.ESCALATION_WEBHOOK_URL:
            db.add(WebhookOutbox(
                id=str(uuid.uuid4()),
                alert_id=alert.id,
                payload_json=alert_payload,
                status="pending",
            ))

    await db.commit()

    if alert_payload is not None:
        publish_alert(alert_payload)
        if settings.ESCALATION_WEBHOOK_URL:
            asyncio.create_task(process_pending_outbox())

    return {
        "response":        response_text,
        "fusion":          fusion,
        "shap":            shap_data,
        "kb_docs":         kb_docs,
        "session_id":      session.id,
        "title":           chat_title,
        "message_id":      user_msg.id,
        "transcript":      transcript,
        "used_groq":       used_groq,
    }
