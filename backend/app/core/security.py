import base64
import hashlib
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from jose import jwt

from app.core.config import settings

logger = logging.getLogger("emocare.security")

_CIPHER_PREFIX_V1 = "v1:"
_revoked_lock = threading.Lock()
_revoked_mem: dict[str, float] = {}
_redis_revocation_client = None
_redis_revocation_attempted = False


def validate_production_secrets() -> None:
    """Fail fast in production if critical secrets are weak or placeholders."""
    if settings.ENVIRONMENT != "production":
        return
    problems = []
    for name in ("SECRET_KEY", "ENCRYPTION_KEY"):
        val = getattr(settings, name, "") or ""
        if len(val) < 32 or "CHANGE_ME" in val.upper():
            problems.append(f"{name} must be at least 32 characters and not a placeholder")
    if problems:
        raise RuntimeError("Insecure production configuration: " + "; ".join(problems))


def hash_password(password: str) -> str:
    pwd_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(pwd_bytes, salt).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire, "type": "access", "jti": str(uuid.uuid4())})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_password_reset_token(data: dict) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(minutes=30)
    to_encode.update(
        {"exp": expire, "type": "password_reset", "jti": str(uuid.uuid4())}
    )
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])


def _get_revocation_redis():
    global _redis_revocation_client, _redis_revocation_attempted
    if _redis_revocation_attempted:
        return _redis_revocation_client
    _redis_revocation_attempted = True
    if not settings.REDIS_URL:
        return None
    try:
        import redis
        _redis_revocation_client = redis.Redis.from_url(
            settings.REDIS_URL,
            socket_connect_timeout=1.5,
            socket_timeout=1.5,
            decode_responses=True,
        )
        _redis_revocation_client.ping()
    except Exception as exc:
        logger.warning("Redis unavailable for JWT revocation (%s) — using in-memory store", exc)
        _redis_revocation_client = None
    return _redis_revocation_client


def revoke_token(jti: str, exp_timestamp: float) -> None:
    """Revoke a JWT ID until its natural expiry."""
    if not jti:
        return
    ttl = max(1, int(exp_timestamp - time.time()))
    client = _get_revocation_redis()
    if client is not None:
        try:
            client.setex(f"revoked_jti:{jti}", ttl, "1")
            return
        except Exception as exc:
            logger.warning("Redis revoke_token error (%s) — using in-memory store", exc)
    with _revoked_lock:
        now = time.time()
        if len(_revoked_mem) > 10_000:
            for k in [k for k, v in _revoked_mem.items() if v <= now]:
                del _revoked_mem[k]
        _revoked_mem[jti] = exp_timestamp


def is_token_revoked(jti: Optional[str]) -> bool:
    if not jti:
        return False
    client = _get_revocation_redis()
    if client is not None:
        try:
            return bool(client.exists(f"revoked_jti:{jti}"))
        except Exception as exc:
            logger.warning("Redis is_token_revoked error (%s) — checking in-memory store", exc)
    with _revoked_lock:
        exp = _revoked_mem.get(jti)
        if exp is None:
            return False
        if time.time() >= exp:
            del _revoked_mem[jti]
            return False
        return True


def reset_revocation_store() -> None:
    """Clear in-memory revocation store (intended for tests)."""
    with _revoked_lock:
        _revoked_mem.clear()


def derive_hkdf_key(user_id: str, purpose: str = "message") -> bytes:
    """Derive a per-user, purpose-separated Fernet key via HKDF-SHA256."""
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=hashlib.sha256(f"emocare:{purpose}".encode("utf-8")).digest(),
        info=f"{purpose}:{user_id}".encode("utf-8"),
    )
    return base64.urlsafe_b64encode(hkdf.derive(settings.ENCRYPTION_KEY.encode("utf-8")))


def _derive_legacy_key(user_id: str) -> bytes:
    raw = hashlib.sha256(f"{settings.ENCRYPTION_KEY}:{user_id}".encode("utf-8")).digest()
    return base64.urlsafe_b64encode(raw)


def encrypt_message(plaintext: str, user_id: str) -> str:
    fernet = Fernet(derive_hkdf_key(user_id, purpose="message"))
    token = fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")
    return f"{_CIPHER_PREFIX_V1}{token}"


def decrypt_message(ciphertext: str, user_id: str) -> str:
    if ciphertext.startswith(_CIPHER_PREFIX_V1):
        fernet = Fernet(derive_hkdf_key(user_id, purpose="message"))
        raw_token = ciphertext[len(_CIPHER_PREFIX_V1):].encode("ascii")
        return fernet.decrypt(raw_token).decode("utf-8")
    # Backward-compatible decryption for pre-HKDF rows
    fernet = Fernet(_derive_legacy_key(user_id))
    return fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
