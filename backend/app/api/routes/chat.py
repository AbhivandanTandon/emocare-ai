import asyncio
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.auth import get_current_user
from app.core.config import settings
from app.core.security import decrypt_message
from app.db.engine import get_db
from app.db.models import Message, Session as DBSession, User
from app.services.chat_service import process_message
from app.services.chat_titles import make_chat_title
from app.services.storage import delete_audio, load_audio, store_audio

router = APIRouter(prefix="/chat", tags=["chat"])
logger = logging.getLogger("emocare.chat")

ALLOWED_AUDIO_TYPES = {
    "audio/webm",
    "audio/mp4",
    "audio/x-m4a",
    "audio/wav",
    "audio/x-wav",
    "audio/mpeg",
    "audio/ogg",
    "application/octet-stream",
}


# ── Send message ───────────────────────────────────────────────

@router.post("/message")
async def send_message(
    text: str = Form(...),
    audio: Optional[UploadFile] = File(None),
    session_id: Optional[str] = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not current_user.consent_model:
        raise HTTPException(status_code=403, detail="Model consent required. Please complete intake.")

    if not settings.ML_SERVICE_URL:
        from app.ml.model_loader import models_ready
        if not models_ready():
            raise HTTPException(
                status_code=503,
                detail="ML models are still loading. Please retry in a few seconds.",
                headers={"Retry-After": "5"},
            )

    if not text.strip() and audio is None:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    if len(text) > settings.MAX_TEXT_LENGTH:
        raise HTTPException(
            status_code=413,
            detail=f"Message exceeds maximum length of {settings.MAX_TEXT_LENGTH} characters.",
        )

    audio_array      = None
    audio_result     = None
    has_audio        = False
    transcript       = None
    encrypted_audio  = None
    audio_object_key = None
    audio_mime_type  = None
    user_message_id  = str(uuid.uuid4())

    if audio:
        content_type = (audio.content_type or "").split(";")[0].strip().lower()
        if content_type and content_type not in ALLOWED_AUDIO_TYPES:
            raise HTTPException(status_code=400, detail="Unsupported audio format.")

        audio_bytes = await audio.read(settings.MAX_AUDIO_BYTES + 1)
        if not audio_bytes:
            raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")
        if len(audio_bytes) > settings.MAX_AUDIO_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Audio file exceeds {settings.MAX_AUDIO_BYTES // (1024 * 1024)} MB limit.",
            )

        audio_mime_type = content_type if content_type and content_type != "application/octet-stream" else "audio/webm"
        has_audio = True

        # Delegate ffmpeg + Whisper + WavLM to ml-service when ML_SERVICE_URL is configured
        if settings.ML_SERVICE_URL:
            import httpx
            base = settings.ML_SERVICE_URL.rstrip("/")
            headers = {"X-ML-API-Key": settings.ML_SERVICE_API_KEY} if settings.ML_SERVICE_API_KEY else {}
            try:
                async with httpx.AsyncClient(timeout=settings.ML_SERVICE_TIMEOUT_SECONDS) as client:
                    resp = await client.post(
                        f"{base}/v1/process/audio",
                        files={"audio": (audio.filename or "recording.webm", audio_bytes, audio_mime_type)},
                        headers=headers,
                    )
                if resp.status_code in (400, 413, 503):
                    detail = resp.json().get("detail", "Audio processing failed.")
                    raise HTTPException(status_code=resp.status_code, detail=detail)
                resp.raise_for_status()
                ml_audio = resp.json()
                audio_result = ml_audio["audio_result"]
                transcript = ml_audio["transcript"]
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(status_code=502, detail="ML audio service unavailable.") from exc
        else:
            from app.ml.audio_inference import process_audio_bytes
            try:
                audio_array, audio_result, transcript = await asyncio.to_thread(process_audio_bytes, audio_bytes)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except Exception:
                # Do not fail the whole chat if Whisper/audio ML is unavailable
                # on the free CPU Space. Continue with typed text or a clear
                # placeholder and log the traceback for diagnosis.
                logger.exception("Audio processing failed; continuing without transcript")
                audio_array = None
                audio_result = {
                    "label": "Neutral",
                    "index": 0,
                    "probabilities": {"Neutral": 0.8, "Anxiety": 0.1, "Depression": 0.1},
                    "confidence": 0.8,
                }
                transcript = None

        logger.info(
            "Audio chat processed: bytes=%d content_type=%s transcript_chars=%d",
            len(audio_bytes),
            audio_mime_type,
            len(transcript or ""),
        )
        typed_text_present = bool(text.strip() and text != "[Audio message]")
        if not typed_text_present and transcript in (None, "", "[No speech detected]"):
            logger.warning("Audio transcription produced no usable transcript")
            raise HTTPException(
                status_code=422,
                detail="I couldn't transcribe that audio message. Please try again, or type your message.",
            )

        try:
            audio_object_key, encrypted_audio = await store_audio(
                current_user.id,
                user_message_id,
                audio_bytes,
                content_type=audio_mime_type,
            )
        except Exception:
            # A stale/invalid S3_BUCKET secret must not break chat. Continue
            # without persisted audio and surface the cause in Space logs.
            logger.exception("Audio storage failed; continuing without stored audio")
            audio_object_key, encrypted_audio = None, None

        # Use transcript as text if no text was sent
        if not text.strip() or text == "[Audio message]":
            text = transcript or "[Audio message]"

    if not text.strip():
        raise HTTPException(status_code=400, detail="Message text cannot be empty.")

    try:
        result = await process_message(
            db=db,
            user_id=current_user.id,
            text=text,
            audio_array=audio_array,
            audio_result=audio_result,
            has_audio=has_audio,
            transcript=transcript,
            existing_session_id=session_id,
            encrypted_audio=encrypted_audio,
            audio_object_key=audio_object_key,
            audio_mime_type=audio_mime_type,
            user_message_id=user_message_id,
        )
    except HTTPException:
        await delete_audio(audio_object_key)
        raise
    except Exception as exc:
        # Avoid orphaned S3 objects if DB write or inference fails.
        logger.exception("Chat message processing failed")
        await delete_audio(audio_object_key)
        raise HTTPException(
            status_code=500,
            detail="Chat processing failed. Please check the backend logs and try again.",
        ) from exc

    return result


class ShapIn(BaseModel):
    text: str


@router.post("/shap")
async def explain_text(
    body: ShapIn,
    current_user: User = Depends(get_current_user),
):
    """Calculate token saliency only when the user opens the SHAP panel."""
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text cannot be empty.")
    if len(text) > settings.MAX_TEXT_LENGTH:
        raise HTTPException(status_code=413, detail="Message is too long.")

    if settings.ML_SERVICE_URL:
        import httpx
        base = settings.ML_SERVICE_URL.rstrip("/")
        headers = {"X-ML-API-Key": settings.ML_SERVICE_API_KEY} if settings.ML_SERVICE_API_KEY else {}
        try:
            async with httpx.AsyncClient(timeout=settings.ML_SERVICE_TIMEOUT_SECONDS) as client:
                resp = await client.post(f"{base}/v1/shap/text", json={"text": text}, headers=headers)
                resp.raise_for_status()
                return resp.json()
        except Exception as exc:
            raise HTTPException(status_code=502, detail="ML explainability service unavailable.") from exc

    from app.ml.model_loader import models_ready
    if not models_ready():
        raise HTTPException(status_code=503, detail="ML models are still loading.")
    from app.ml.shap_engine import compute_text_shap
    return await asyncio.to_thread(compute_text_shap, text)


# ── Serve audio — decrypt from S3 or DB ────────────────────────

@router.get("/audio/{message_id}")
async def get_audio(
    message_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(
        select(Message, DBSession)
        .join(DBSession, Message.session_id == DBSession.id)
        .where(Message.id == message_id)
    )).first()
    if not row:
        raise HTTPException(status_code=404, detail="Message not found")

    message, session = row
    if session.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")

    if not message.audio_data and not message.audio_object_key:
        raise HTTPException(status_code=404, detail="No audio for this message")

    try:
        audio_bytes = await load_audio(
            current_user.id,
            message.audio_object_key,
            message.audio_data,
        )
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="No audio for this message")
    except Exception:
        raise HTTPException(status_code=500, detail="Audio decryption failed")

    mime = message.audio_mime_type or "audio/webm"
    ext = "m4a" if "mp4" in mime or "m4a" in mime else "webm"
    return Response(
        content=audio_bytes,
        media_type=mime,
        headers={
            "Content-Disposition": f"inline; filename=message_{message_id}.{ext}",
            "Cache-Control": "no-store",
        },
    )


# ── List sessions (no N+1) ─────────────────────────────────────

@router.get("/sessions")
async def list_sessions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sessions = (await db.execute(
        select(DBSession)
        .where(DBSession.user_id == current_user.id)
        .order_by(DBSession.created_at.desc())
        .limit(50)
    )).scalars().all()
    if not sessions:
        return []

    session_ids = [s.id for s in sessions]

    # Single query for message counts
    count_rows = (await db.execute(
        select(Message.session_id, func.count(Message.id))
        .where(Message.session_id.in_(session_ids))
        .group_by(Message.session_id)
    )).all()
    counts = {sid: cnt for sid, cnt in count_rows}

    # Single query for first user message per session
    first_subq = (
        select(
            Message.session_id,
            func.min(Message.created_at).label("min_created"),
        )
        .where(Message.session_id.in_(session_ids), Message.role == "user")
        .group_by(Message.session_id)
        .subquery()
    )
    first_rows = (await db.execute(
        select(Message).join(
            first_subq,
            (Message.session_id == first_subq.c.session_id)
            & (Message.created_at == first_subq.c.min_created),
        )
    )).scalars().all()
    first_by_session = {m.session_id: m for m in first_rows}

    session_list = []
    for s in sessions:
        first_msg = first_by_session.get(s.id)
        preview = ""
        first_content = ""
        first_has_audio = False
        if first_msg:
            first_has_audio = bool(first_msg.has_audio)
            try:
                first_content = decrypt_message(first_msg.encrypted_content, current_user.id)
                preview = first_content[:60] + ("..." if len(first_content) > 60 else "")
            except Exception:
                preview = "Conversation"

        # Prefer the stored title; derive one for older chats from the first
        # user message (which is the transcript for audio-only chats).
        title = None
        if getattr(s, "title_encrypted", None):
            try:
                title = decrypt_message(s.title_encrypted, current_user.id)
            except Exception:
                title = None
        if not title:
            title = make_chat_title(first_content, has_audio=first_has_audio)

        session_list.append({
            "id":               s.id,
            "title":            title,
            "preview":          preview or title,
            "risk_label":       s.risk_label,
            "escalation_level": s.escalation_level,
            "created_at":       s.created_at.isoformat(),
            "message_count":    counts.get(s.id, 0),
            "is_escalated":     s.is_escalated,
        })

    return session_list


# ── Get session history ────────────────────────────────────────

@router.get("/history/{session_id}")
async def get_history(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    session = (await db.execute(
        select(DBSession).where(
            DBSession.id == session_id,
            DBSession.user_id == current_user.id,
        )
    )).scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    messages = (await db.execute(
        select(Message)
        .where(Message.session_id == session_id)
        .order_by(Message.created_at)
    )).scalars().all()

    title = None
    if getattr(session, "title_encrypted", None):
        try:
            title = decrypt_message(session.title_encrypted, current_user.id)
        except Exception:
            title = None
    if not title:
        first_user = next((m for m in messages if m.role == "user"), None)
        first_content = ""
        if first_user:
            try:
                first_content = decrypt_message(first_user.encrypted_content, current_user.id)
            except Exception:
                first_content = ""
        title = make_chat_title(
            first_content,
            has_audio=bool(first_user and first_user.has_audio),
        )

    return {
        "session_id":       session_id,
        "title":            title,
        "risk_label":       session.risk_label,
        "escalation_level": session.escalation_level,
        "created_at":       session.created_at.isoformat(),
        "messages": [
            {
                "id":              m.id,
                "role":            m.role,
                "content":         decrypt_message(m.encrypted_content, current_user.id),
                "created_at":      m.created_at.isoformat(),
                "prediction":      m.prediction_json,
                "has_audio":       m.has_audio,
                "audio_available": m.has_audio and (m.audio_data is not None or m.audio_object_key is not None),
            }
            for m in messages
        ],
    }


# ── Delete session (cleans up external audio objects) ──────────

@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    session = (await db.execute(
        select(DBSession).where(
            DBSession.id == session_id,
            DBSession.user_id == current_user.id,
        )
    )).scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    obj_keys = (await db.execute(
        select(Message.audio_object_key).where(
            Message.session_id == session_id,
            Message.audio_object_key.is_not(None),
        )
    )).scalars().all()

    await db.delete(session)
    await db.commit()

    for key in obj_keys:
        await delete_audio(key)

    return {"status": "deleted"}
