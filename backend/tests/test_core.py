import os
import sys
from pathlib import Path

# Provide minimal env defaults before importing app modules
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://user:pass@localhost:5432/emocare_test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-unit-tests")
os.environ.setdefault("ENCRYPTION_KEY", "test-encryption-key-for-unit-tests")
os.environ.setdefault("ENVIRONMENT", "test")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.fernet import InvalidToken
import pytest

from app.core.email import _esc
from app.core.rate_limit import check_rate_limit, reset_in_memory_limiter
from app.core.security import (
    create_access_token,
    decode_token,
    decrypt_message,
    encrypt_message,
    hash_password,
    verify_password,
)
from app.ml.fusion import fuse
from app.services.storage import decrypt_audio_bytes, encrypt_audio_bytes


def test_password_hash_and_verify():
    hashed = hash_password("S3cure!Passw0rd")
    assert hashed != "S3cure!Passw0rd"
    assert verify_password("S3cure!Passw0rd", hashed)
    assert not verify_password("wrong-password", hashed)


def test_jwt_access_token_roundtrip():
    token = create_access_token({"sub": "user-123", "role": "user"})
    payload = decode_token(token)
    assert payload["sub"] == "user-123"
    assert payload["role"] == "user"
    assert payload["type"] == "access"


def test_message_encryption_isolated_per_user():
    ct = encrypt_message("feeling anxious today", "user-a")
    assert ct != "feeling anxious today"
    assert decrypt_message(ct, "user-a") == "feeling anxious today"
    with pytest.raises(InvalidToken):
        decrypt_message(ct, "user-b")


def test_audio_encryption_isolated_per_user():
    raw = b"\x1a\x45\xdf\xa3dummy-webm-bytes"
    ct = encrypt_audio_bytes("user-a", raw)
    assert decrypt_audio_bytes("user-a", ct) == raw
    with pytest.raises(InvalidToken):
        decrypt_audio_bytes("user-b", ct)


def test_email_html_escape():
    payload = '<script>alert("xss")</script>'
    escaped = _esc(payload)
    assert "<script>" not in escaped
    assert "&lt;script&gt;" in escaped
    assert "&quot;" in escaped


def test_fusion_safety_override_imminent():
    neutral = {"probabilities": {"Neutral": 0.9, "Anxiety": 0.05, "Depression": 0.05}}
    result = fuse(neutral, neutral, "I want to kill myself")
    assert result["clinical"]["escalation_level"] == "Imminent"
    assert result["clinical"]["flag_suicidal_content"] is True
    assert result["clinical"]["requires_review"] is True


def test_fusion_weighted_probabilities():
    text_res = {"probabilities": {"Neutral": 0.1, "Anxiety": 0.8, "Depression": 0.1}}
    audio_res = {"probabilities": {"Neutral": 0.8, "Anxiety": 0.1, "Depression": 0.1}}
    result = fuse(text_res, audio_res, "I feel restless")
    assert result["label"] == "Anxiety"
    assert abs(result["probabilities"]["Anxiety"] - (0.8 * 0.55 + 0.1 * 0.45)) < 1e-4
    assert result["clinical"]["cross_modal_agree"] is False


def test_rate_limiter_enforces_limit():
    reset_in_memory_limiter()
    for _ in range(3):
        allowed, retry = check_rate_limit("test:key", limit=3, window=60)
        assert allowed is True
        assert retry == 0
    allowed, retry = check_rate_limit("test:key", limit=3, window=60)
    assert allowed is False
    assert retry >= 1


def test_appointment_state_transitions():
    from app.api.routes.appointments import validate_transition

    assert validate_transition("pending", "confirmed") is True
    assert validate_transition("pending", "cancelled") is True
    assert validate_transition("pending", "completed") is False
    assert validate_transition("confirmed", "completed") is True
    assert validate_transition("completed", "cancelled") is False
    assert validate_transition("cancelled", "confirmed") is False


def test_multilingual_and_obfuscated_safety_detection():
    from app.ml.safety import check_safety

    assert check_safety("I want to k1ll my$elf")["imminent_flag"] is True
    assert check_safety("thinking about s.u.i.c.i.d.e")["imminent_flag"] is True
    assert check_safety("mujhe marna chahta hu")["imminent_flag"] is True
    assert check_safety("जीने का मन नहीं है")["imminent_flag"] is True
    assert check_safety("I want to h.u.r.t myself")["high_risk_flag"] is True
    assert check_safety("Having a calm sunny day")["any_safety_flag"] is False


def test_llm_output_safety_filter():
    from app.ml.safety import sanitize_llm_response

    leaked = "The RoBERTa model had high Shannon entropy.\nLet's take a breath together."
    cleaned = sanitize_llm_response(leaked, "Low")
    assert "RoBERTa" not in cleaned
    assert "Shannon entropy" not in cleaned
    assert "take a breath" in cleaned

    imminent = sanitize_llm_response("Please stay safe.", "Imminent")
    assert "14416" in imminent
    assert "112" in imminent


def test_escalation_webhook_hmac_signature():
    import hashlib
    import hmac
    from app.services.escalation import sign_payload

    body = b'{"id":"a1","level":"Imminent"}'
    secret = "test-webhook-secret"
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert sign_payload(body, secret) == expected


def test_audit_log_model_registered():
    from app.db.models import AuditLog

    assert AuditLog.__tablename__ == "audit_logs"
    assert "ix_audit_logs_action_ts" in {idx.name for idx in AuditLog.__table__.indexes}

