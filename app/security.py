import hashlib
import hmac
import json
import time
from typing import Any


def canonicalize_payload(payload: dict[str, Any]) -> bytes:
    """Serialize payload deterministically for HMAC signing and transmission."""
    return json.dumps(payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8")


def sign_payload(
    raw_body: bytes,
    secret: str,
    timestamp: int | None = None,
    scheme: str = "v1",
) -> tuple[str, int, str]:
    """Compute an HMAC-SHA256 webhook signature header.

    Signed message format: ``f"{timestamp}.{raw_body}"``
    Header format: ``t=<unix_ts>,v1=<hex_hmac_sha256>``
    """
    ts = int(time.time()) if timestamp is None else int(timestamp)
    signed_content = f"{ts}.".encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()
    header = f"t={ts},{scheme}={digest}"
    return header, ts, digest


def parse_signature_header(header: str) -> tuple[int, dict[str, list[str]]]:
    """Parse ``t=<ts>,v1=<sig>`` header into timestamp and scheme->signatures mapping."""
    if not header or not header.strip():
        raise ValueError("Missing signature header")

    timestamp: int | None = None
    signatures: dict[str, list[str]] = {}

    for part in header.split(","):
        part = part.strip()
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key == "t":
            try:
                timestamp = int(value)
            except ValueError as exc:
                raise ValueError("Invalid signature timestamp") from exc
        else:
            signatures.setdefault(key, []).append(value)

    if timestamp is None:
        raise ValueError("Missing timestamp component in signature header")
    if not signatures:
        raise ValueError("Missing signature digest component in signature header")

    return timestamp, signatures


def verify_signature(
    raw_body: bytes,
    header: str,
    secret: str,
    tolerance_seconds: int = 300,
    now: int | None = None,
    scheme: str = "v1",
) -> dict[str, Any]:
    """Verify HMAC-SHA256 webhook signature with constant-time compare & replay check."""
    current_ts = int(time.time()) if now is None else int(now)

    try:
        timestamp, signatures = parse_signature_header(header)
    except ValueError as exc:
        return {
            "valid": False,
            "reason": str(exc),
            "timestamp": None,
            "age_seconds": None,
            "expected_digest": None,
            "received_digest": None,
        }

    age_seconds = current_ts - timestamp
    signed_content = f"{timestamp}.".encode("utf-8") + raw_body
    expected_digest = hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()
    candidates = signatures.get(scheme, [])
    received_digest = candidates[0] if candidates else None

    if not candidates:
        return {
            "valid": False,
            "reason": f"Signature scheme '{scheme}' not present in header",
            "timestamp": timestamp,
            "age_seconds": age_seconds,
            "expected_digest": expected_digest,
            "received_digest": None,
        }

    if abs(age_seconds) > tolerance_seconds:
        return {
            "valid": False,
            "reason": f"Timestamp outside tolerance window ({age_seconds}s vs ±{tolerance_seconds}s)",
            "timestamp": timestamp,
            "age_seconds": age_seconds,
            "expected_digest": expected_digest,
            "received_digest": received_digest,
        }

    is_match = any(hmac.compare_digest(expected_digest, candidate) for candidate in candidates)
    return {
        "valid": is_match,
        "reason": "Signature verified (HMAC-SHA256 match within replay window)" if is_match else "HMAC-SHA256 digest mismatch",
        "timestamp": timestamp,
        "age_seconds": age_seconds,
        "expected_digest": expected_digest,
        "received_digest": received_digest,
    }


def mask_secret(secret: str) -> str:
    """Return a safe preview of a signing secret for API responses."""
    if len(secret) <= 12:
        return "****"
    return f"{secret[:10]}...{secret[-4:]}"
