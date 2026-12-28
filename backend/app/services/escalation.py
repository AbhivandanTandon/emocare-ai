"""
Out-of-band crisis escalation dispatcher & in-process SSE alert broker.

- Sends metadata-only (PHI-free) alert payloads with HMAC-SHA256 signatures
  to ESCALATION_WEBHOOK_URL (PagerDuty / Slack / Opsgenie / Twilio bridge).
- Fans out new alerts to connected admin/therapist SSE streams.
"""
import asyncio
import hashlib
import hmac
import json
import logging
from typing import AsyncGenerator

import httpx

from app.core.config import settings

logger = logging.getLogger("emocare.escalation")

_subscribers: set[asyncio.Queue] = set()


def sign_payload(body_bytes: bytes, secret: str) -> str:
    """Compute hex HMAC-SHA256 signature for outbound webhook authenticity."""
    return hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    _subscribers.add(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    _subscribers.discard(q)


def publish_alert(payload: dict) -> None:
    """Non-blocking fan-out to all connected SSE listeners."""
    for q in list(_subscribers):
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            logger.warning("Dropping SSE alert for slow subscriber")


async def sse_event_stream(q: asyncio.Queue) -> AsyncGenerator[str, None]:
    try:
        while True:
            try:
                payload = await asyncio.wait_for(q.get(), timeout=25.0)
                yield f"event: crisis_alert\ndata: {json.dumps(payload)}\n\n"
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"
    finally:
        unsubscribe(q)


async def dispatch_escalation_webhook(payload: dict) -> bool:
    """Deliver a signed, PHI-free alert payload to ESCALATION_WEBHOOK_URL."""
    url = settings.ESCALATION_WEBHOOK_URL
    if not url:
        return False

    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if settings.ESCALATION_WEBHOOK_SECRET:
        headers["X-EmoCare-Signature"] = sign_payload(body, settings.ESCALATION_WEBHOOK_SECRET)

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(url, content=body, headers=headers)
            resp.raise_for_status()
        logger.info("Escalation webhook delivered (status=%d)", resp.status_code)
        return True
    except Exception as exc:
        logger.error("Escalation webhook failed: %s", exc)
        return False
