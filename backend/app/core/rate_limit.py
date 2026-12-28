"""
Lightweight fixed-window rate limiter with optional Redis backend and
thread-safe in-memory fallback for single-node / local development.
"""
import logging
import threading
import time
from typing import Optional

from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.config import settings

logger = logging.getLogger("emocare.ratelimit")

# (path_prefix, method) -> (max_requests, window_seconds)
RATE_RULES: list[tuple[str, Optional[str], int, int]] = [
    ("/api/auth/login", "POST", 10, 60),
    ("/api/auth/register", "POST", 5, 60),
    ("/api/chat/message", "POST", 20, 60),
    ("/api/", None, 120, 60),
]

_DEFAULT_RULE = (120, 60)

_mem_lock = threading.Lock()
_mem_buckets: dict[str, tuple[int, float]] = {}

_redis_client = None
_redis_init_attempted = False


def _get_redis():
    global _redis_client, _redis_init_attempted
    if _redis_init_attempted:
        return _redis_client
    _redis_init_attempted = True
    if not settings.REDIS_URL:
        return None
    try:
        import redis
        _redis_client = redis.Redis.from_url(
            settings.REDIS_URL,
            socket_connect_timeout=1.5,
            socket_timeout=1.5,
            decode_responses=True,
        )
        _redis_client.ping()
        logger.info("Rate limiter connected to Redis")
    except Exception as exc:
        logger.warning("Redis unavailable (%s) — falling back to in-memory rate limiter", exc)
        _redis_client = None
    return _redis_client


def _match_rule(path: str, method: str) -> tuple[str, int, int]:
    for prefix, rule_method, limit, window in RATE_RULES:
        if path.startswith(prefix) and (rule_method is None or rule_method == method):
            return prefix, limit, window
    return path, _DEFAULT_RULE[0], _DEFAULT_RULE[1]


def check_rate_limit(key: str, limit: int, window: int) -> tuple[bool, int]:
    """Return (allowed, retry_after_seconds)."""
    client = _get_redis()
    if client is not None:
        try:
            pipe = client.pipeline()
            pipe.incr(key)
            pipe.ttl(key)
            count, ttl = pipe.execute()
            if ttl < 0:
                client.expire(key, window)
                ttl = window
            if count > limit:
                return False, max(1, int(ttl))
            return True, 0
        except Exception as exc:
            logger.warning("Redis rate limit error (%s) — using in-memory fallback", exc)

    now = time.monotonic()
    with _mem_lock:
        # Opportunistic cleanup when map grows large
        if len(_mem_buckets) > 10_000:
            expired = [k for k, (_, exp) in _mem_buckets.items() if exp <= now]
            for k in expired:
                del _mem_buckets[k]

        count, expires_at = _mem_buckets.get(key, (0, now + window))
        if now >= expires_at:
            count, expires_at = 0, now + window
        count += 1
        _mem_buckets[key] = (count, expires_at)
        if count > limit:
            return False, max(1, int(expires_at - now) + 1)
        return True, 0


def reset_in_memory_limiter() -> None:
    """Clear in-memory rate limit buckets (intended for tests)."""
    with _mem_lock:
        _mem_buckets.clear()


async def rate_limit_middleware(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/api/") or path in ("/api/health", "/api/readyz"):
        return await call_next(request)

    forwarded = request.headers.get("X-Forwarded-For", "")
    client_ip = forwarded.split(",")[0].strip() if forwarded else (
        request.client.host if request.client else "unknown"
    )
    bucket_prefix, limit, window = _match_rule(path, request.method)
    key = f"rl:{bucket_prefix}:{request.method}:{client_ip}"

    allowed, retry_after = check_rate_limit(key, limit, window)
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={"detail": "Too many requests. Please try again later."},
            headers={"Retry-After": str(retry_after)},
        )

    return await call_next(request)
