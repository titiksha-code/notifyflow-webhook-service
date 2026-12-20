import time
from app.security import canonicalize_payload, mask_secret, sign_payload, verify_signature


def test_sign_and_verify_valid_signature():
    body = canonicalize_payload({"event": "order.created", "amount": 99.5})
    secret = "whsec_super_secret_test_key_123456"
    header, ts, digest = sign_payload(body, secret, timestamp=1700000000)

    assert header == f"t=1700000000,v1={digest}"
    result = verify_signature(body, header, secret, tolerance_seconds=300, now=1700000010)
    assert result["valid"] is True
    assert result["timestamp"] == ts
    assert result["age_seconds"] == 10
    assert result["received_digest"] == result["expected_digest"]


def test_verify_rejects_tampered_payload():
    secret = "whsec_super_secret_test_key_123456"
    now = int(time.time())
    body = canonicalize_payload({"amount": 100})
    header, _, _ = sign_payload(body, secret, timestamp=now)

    tampered = canonicalize_payload({"amount": 999999})
    result = verify_signature(tampered, header, secret, now=now)
    assert result["valid"] is False
    assert "mismatch" in result["reason"].lower()


def test_verify_rejects_wrong_secret():
    body = canonicalize_payload({"id": "evt_1"})
    now = int(time.time())
    header, _, _ = sign_payload(body, "whsec_correct_secret_key", timestamp=now)
    result = verify_signature(body, header, "whsec_wrong_secret_key", now=now)
    assert result["valid"] is False


def test_verify_rejects_expired_timestamp():
    secret = "whsec_super_secret_test_key_123456"
    body = canonicalize_payload({"id": "evt_1"})
    header, _, _ = sign_payload(body, secret, timestamp=1700000000)

    result = verify_signature(body, header, secret, tolerance_seconds=300, now=1700001000)
    assert result["valid"] is False
    assert "tolerance" in result["reason"].lower()


def test_verify_rejects_malformed_header():
    body = b'{"hello":"world"}'
    assert verify_signature(body, "", "secret")["valid"] is False
    assert verify_signature(body, "v1=abc", "secret")["valid"] is False
    assert verify_signature(body, "t=notanint,v1=abc", "secret")["valid"] is False
    assert verify_signature(body, "t=1700000000,v2=abc", "secret")["valid"] is False


def test_mask_secret():
    assert mask_secret("short") == "****"
    masked = mask_secret("whsec_notifyflow_demo_secret_2026")
    assert masked.startswith("whsec_noti")
    assert masked.endswith("2026")
    assert "demo_secret" not in masked
