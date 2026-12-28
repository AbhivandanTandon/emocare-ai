"""
Pluggable encrypted audio storage backend.

- When S3_BUCKET is configured: uploads per-user Fernet-encrypted bytes to
  S3-compatible object storage (AWS S3 / GCS / Cloudflare R2) with SSE-KMS or
  AES256 encryption, storing only the object key in PostgreSQL.
- When S3_BUCKET is empty (default local dev): returns the encrypted base64
  payload to be stored in messages.audio_data.
"""
import asyncio
import base64
import hashlib
import logging
from typing import Optional

from cryptography.fernet import Fernet

from app.core.config import settings

logger = logging.getLogger("emocare.storage")

_s3_client = None


def _audio_fernet(user_id: str) -> Fernet:
    raw = hashlib.sha256(f"audio:{settings.ENCRYPTION_KEY}:{user_id}".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(raw))


def encrypt_audio_bytes(user_id: str, audio_bytes: bytes) -> bytes:
    return _audio_fernet(user_id).encrypt(audio_bytes)


def decrypt_audio_bytes(user_id: str, token: bytes) -> bytes:
    return _audio_fernet(user_id).decrypt(token)


def _get_s3_client():
    global _s3_client
    if _s3_client is not None:
        return _s3_client
    import boto3
    kwargs = {"region_name": settings.S3_REGION}
    if settings.S3_ENDPOINT_URL:
        kwargs["endpoint_url"] = settings.S3_ENDPOINT_URL
    _s3_client = boto3.client("s3", **kwargs)
    return _s3_client


def _put_s3_sync(object_key: str, payload: bytes, content_type: str) -> None:
    client = _get_s3_client()
    extra = {
        "Bucket": settings.S3_BUCKET,
        "Key": object_key,
        "Body": payload,
        "ContentType": content_type or "application/octet-stream",
    }
    if settings.S3_KMS_KEY_ID:
        extra["ServerSideEncryption"] = "aws:kms"
        extra["SSEKMSKeyId"] = settings.S3_KMS_KEY_ID
    else:
        extra["ServerSideEncryption"] = "AES256"
    client.put_object(**extra)


def _get_s3_sync(object_key: str) -> bytes:
    client = _get_s3_client()
    resp = client.get_object(Bucket=settings.S3_BUCKET, Key=object_key)
    return resp["Body"].read()


def _delete_s3_sync(object_key: str) -> None:
    client = _get_s3_client()
    client.delete_object(Bucket=settings.S3_BUCKET, Key=object_key)


async def store_audio(
    user_id: str,
    message_id: str,
    audio_bytes: bytes,
    content_type: str = "audio/webm",
) -> tuple[Optional[str], Optional[str]]:
    """
    Encrypt audio and store it.
    Returns (audio_object_key, inline_audio_data).
    """
    encrypted = encrypt_audio_bytes(user_id, audio_bytes)
    if settings.S3_BUCKET:
        object_key = f"audio/{user_id}/{message_id}.enc"
        await asyncio.to_thread(_put_s3_sync, object_key, encrypted, content_type)
        return object_key, None
    return None, encrypted.decode("ascii")


async def load_audio(
    user_id: str,
    audio_object_key: Optional[str],
    audio_data: Optional[str],
) -> bytes:
    if audio_object_key and settings.S3_BUCKET:
        encrypted = await asyncio.to_thread(_get_s3_sync, audio_object_key)
        return decrypt_audio_bytes(user_id, encrypted)
    if audio_data:
        return decrypt_audio_bytes(user_id, audio_data.encode("ascii"))
    raise FileNotFoundError("No audio payload found")


async def delete_audio(audio_object_key: Optional[str]) -> None:
    if not audio_object_key or not settings.S3_BUCKET:
        return
    try:
        await asyncio.to_thread(_delete_s3_sync, audio_object_key)
    except Exception as exc:
        logger.warning("Failed to delete audio object %s: %s", audio_object_key, exc)
