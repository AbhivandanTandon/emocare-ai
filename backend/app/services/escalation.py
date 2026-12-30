"""
Out-of-band crisis escalation dispatcher, Redis Pub/Sub SSE alert broker,
and durable WebhookOutbox retry worker.
"""
import asyncio
import hashlib
import hmac
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import AsyncGenerator

import httpx
from sqlalchemy import select

from app.core.config import settings

logger = logging.getLogger("emocare.escalation")

ALERT_CHANNEL = "emocare:crisis_alerts"
MAX_WEBHOOK_ATTEMPTS = 5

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


def _fanout_local(payload: dict) -> None:
    for q in list(_subscribers):
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            logger.warning("Dropping SSE alert for slow subscriber")


def publish_alert(payload: dict) -> None:
    """
    Publish alert to Redis Pub/Sub (multi-replica fan-out) when configured,
    falling back to in-process fan-out if Redis is absent/unreachable.
    """
    if settings.REDIS_URL:
        try:
            import redis
            client = redis.Redis.from_url(
                settings.REDIS_URL,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
                decode_responses=True,
            )
            client.publish(ALERT_CHANNEL, json.dumps(payload))
            return
        except Exception as exc:
            logger.warning("Redis alert publish failed (%s) — falling back to local fan-out", exc)
    _fanout_local(payload)


async def run_redis_alert_listener(stop_event: asyncio.Event) -> None:
    """Subscribe to Redis Pub/Sub channel and forward alerts to local SSE queues."""
    if not settings.REDIS_URL:
        return
    try:
        import redis.asyncio as aioredis
    except ImportError:
        logger.warning("redis.asyncio unavailable — using in-process SSE only")
        return

    while not stop_event.is_set():
        client = None
        pubsub = None
        try:
            client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
            pubsub = client.pubsub()
            await pubsub.subscribe(ALERT_CHANNEL)
            logger.info("Subscribed to Redis alert channel %s", ALERT_CHANNEL)
            while not stop_event.is_set():
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if msg and msg.get("data"):
                    try:
                        _fanout_local(json.loads(msg["data"]))
                    except json.JSONDecodeError:
                        pass
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("Redis alert listener error (%s) — retrying in 5s", exc)
            await asyncio.sleep(5.0)
        finally:
            if pubsub is not None:
                try:
                    await pubsub.unsubscribe(ALERT_CHANNEL)
                    await pubsub.aclose()
                except Exception:
                    pass
            if client is not None:
                try:
                    await client.aclose()
                except Exception:
                    pass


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


async def dispatch_escalation_webhook(payload: dict) -> tuple[bool, str]:
    """Deliver a signed, PHI-free alert payload. Returns (ok, error_message)."""
    url = settings.ESCALATION_WEBHOOK_URL
    if not url:
        return True, ""

    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if settings.ESCALATION_WEBHOOK_SECRET:
        headers["X-EmoCare-Signature"] = sign_payload(body, settings.ESCALATION_WEBHOOK_SECRET)

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(url, content=body, headers=headers)
            resp.raise_for_status()
        logger.info("Escalation webhook delivered (status=%d)", resp.status_code)
        return True, ""
    except Exception as exc:
        logger.error("Escalation webhook failed: %s", exc)
        return False, str(exc)[:500]


async def process_pending_outbox() -> int:
    """Attempt delivery for due WebhookOutbox rows. Returns count processed."""
    if not settings.ESCALATION_WEBHOOK_URL:
        return 0
    from app.db.engine import AsyncSessionLocal
    from app.db.models import WebhookOutbox

    now = datetime.now(timezone.utc)
    processed = 0
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(WebhookOutbox)
            .where(WebhookOutbox.status == "pending", WebhookOutbox.next_retry_at <= now)
            .order_by(WebhookOutbox.created_at)
            .limit(20)
        )).scalars().all()
        for row in rows:
            processed += 1
            ok, err = await dispatch_escalation_webhook(row.payload_json)
            row.attempts += 1
            if ok:
                row.status = "sent"
                row.last_error = None
            else:
                row.last_error = err
                if row.attempts >= MAX_WEBHOOK_ATTEMPTS:
                    row.status = "failed"
                else:
                    backoff_s = min(300, 5 * (2 ** (row.attempts - 1)))
                    row.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=backoff_s)
        if processed:
            await db.commit()
    return processed


async def run_outbox_worker(stop_event: asyncio.Event, interval_seconds: float = 10.0) -> None:
    """Background worker retrying pending crisis webhooks with exponential backoff."""
    while not stop_event.is_set():
        try:
            await process_pending_outbox()
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning("Outbox worker iteration failed: %s", exc)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            pass
