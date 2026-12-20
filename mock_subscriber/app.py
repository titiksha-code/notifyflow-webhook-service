"""Mock Subscriber Service (port 8001).

Provides three webhook receiver endpoints:
- POST /webhooks/success  -> verifies HMAC-SHA256 signature and returns 200 OK
- POST /webhooks/flaky    -> fails with 503 for the first N attempts, then 200 OK
- POST /webhooks/fail     -> always returns 500 Internal Server Error (triggers DLQ)
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app.security import verify_signature

STATIC_DIR = Path(__file__).parent / "static"


class SubscriberState:
    def __init__(self) -> None:
        self.secret: str = os.getenv("MOCK_SUBSCRIBER_SECRET", "whsec_notifyflow_demo_secret_2026")
        self.tolerance_seconds: int = int(os.getenv("SIGNATURE_TOLERANCE_SECONDS", "300"))
        self.flaky_fail_count: int = int(os.getenv("FLAKY_FAIL_COUNT", "1"))
        self.receipts: list[dict[str, Any]] = []
        self.flaky_seen: dict[str, int] = {}

    def reset(self) -> None:
        self.receipts.clear()
        self.flaky_seen.clear()


state = SubscriberState()

app = FastAPI(
    title="NotifyFlow Mock Subscriber",
    description="Reference webhook consumer that verifies X-Webhook-Signature (HMAC-SHA256) and simulates success, flaky, and failing endpoints.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _record_receipt(
    endpoint: str,
    status_code: int,
    raw_body: bytes,
    headers: dict[str, str],
    verification: dict[str, Any],
    note: str,
) -> dict[str, Any]:
    try:
        parsed_body = json.loads(raw_body.decode("utf-8"))
    except Exception:
        parsed_body = {"raw": raw_body.decode("utf-8", errors="replace")}

    receipt = {
        "receipt_id": f"rcpt_{len(state.receipts) + 1:04d}",
        "endpoint": endpoint,
        "http_status": status_code,
        "received_at": datetime.now(timezone.utc).isoformat(),
        "event_id": headers.get("x-webhook-event-id") or parsed_body.get("id"),
        "event_type": headers.get("x-webhook-event") or parsed_body.get("type"),
        "delivery_id": headers.get("x-webhook-id") or parsed_body.get("delivery_id"),
        "attempt": int(headers.get("x-webhook-attempt", "1")),
        "signature_header": headers.get("x-webhook-signature", ""),
        "verification": verification,
        "headers": {
            k: v
            for k, v in headers.items()
            if k.lower().startswith("x-webhook") or k.lower() in ("content-type", "user-agent")
        },
        "payload": parsed_body,
        "raw_body_bytes": len(raw_body),
        "note": note,
    }
    state.receipts.insert(0, receipt)
    return receipt


@app.get("/", include_in_schema=False)
@app.get("/ui", include_in_schema=False)
def ui() -> Response:
    ui_path = STATIC_DIR / "subscriber.html"
    if ui_path.exists():
        return FileResponse(ui_path)
    return JSONResponse({"service": "NotifyFlow Mock Subscriber", "receipts": len(state.receipts)})


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "healthy",
        "service": "mock-subscriber",
        "receipts_count": len(state.receipts),
        "secret_configured": bool(state.secret),
    }


@app.get("/receipts")
def list_receipts() -> dict[str, Any]:
    verified_count = sum(1 for r in state.receipts if r["verification"]["valid"])
    return {
        "total": len(state.receipts),
        "verified": verified_count,
        "invalid": len(state.receipts) - verified_count,
        "receipts": state.receipts,
    }


@app.post("/receipts/reset")
def reset_receipts() -> dict[str, str]:
    state.reset()
    return {"status": "reset"}


@app.post("/webhooks/success")
async def webhook_success(request: Request) -> JSONResponse:
    raw_body = await request.body()
    headers = {k.lower(): v for k, v in request.headers.items()}
    sig_header = headers.get("x-webhook-signature", "")
    verification = verify_signature(
        raw_body=raw_body,
        header=sig_header,
        secret=state.secret,
        tolerance_seconds=state.tolerance_seconds,
    )
    if not verification["valid"]:
        _record_receipt(
            endpoint="/webhooks/success",
            status_code=401,
            raw_body=raw_body,
            headers=headers,
            verification=verification,
            note="Rejected: signature verification failed",
        )
        return JSONResponse(
            status_code=401,
            content={"received": False, "verified": False, "reason": verification["reason"]},
        )

    receipt = _record_receipt(
        endpoint="/webhooks/success",
        status_code=200,
        raw_body=raw_body,
        headers=headers,
        verification=verification,
        note="Accepted: HMAC-SHA256 signature verified",
    )
    return JSONResponse(
        status_code=200,
        content={
            "received": True,
            "verified": True,
            "receipt_id": receipt["receipt_id"],
            "event_id": receipt["event_id"],
        },
    )


@app.post("/webhooks/flaky")
async def webhook_flaky(request: Request) -> JSONResponse:
    raw_body = await request.body()
    headers = {k.lower(): v for k, v in request.headers.items()}
    sig_header = headers.get("x-webhook-signature", "")
    delivery_id = headers.get("x-webhook-id", "unknown")
    verification = verify_signature(
        raw_body=raw_body,
        header=sig_header,
        secret=state.secret,
        tolerance_seconds=state.tolerance_seconds,
    )

    seen = state.flaky_seen.get(delivery_id, 0) + 1
    state.flaky_seen[delivery_id] = seen

    if seen <= state.flaky_fail_count:
        _record_receipt(
            endpoint="/webhooks/flaky",
            status_code=503,
            raw_body=raw_body,
            headers=headers,
            verification=verification,
            note=f"Simulated transient outage (failure #{seen}/{state.flaky_fail_count})",
        )
        return JSONResponse(
            status_code=503,
            content={"error": "Upstream dependency temporarily unavailable", "attempt_seen": seen},
        )

    receipt = _record_receipt(
        endpoint="/webhooks/flaky",
        status_code=200,
        raw_body=raw_body,
        headers=headers,
        verification=verification,
        note=f"Recovered on attempt #{seen} with verified signature",
    )
    return JSONResponse(
        status_code=200,
        content={"received": True, "verified": verification["valid"], "receipt_id": receipt["receipt_id"]},
    )


@app.post("/webhooks/fail")
async def webhook_fail(request: Request) -> JSONResponse:
    raw_body = await request.body()
    headers = {k.lower(): v for k, v in request.headers.items()}
    sig_header = headers.get("x-webhook-signature", "")
    verification = verify_signature(
        raw_body=raw_body,
        header=sig_header,
        secret=state.secret,
        tolerance_seconds=state.tolerance_seconds,
    )
    _record_receipt(
        endpoint="/webhooks/fail",
        status_code=500,
        raw_body=raw_body,
        headers=headers,
        verification=verification,
        note="Simulated permanent 500 error (downstream service crash)",
    )
    return JSONResponse(
        status_code=500,
        content={"error": "Internal Server Error", "detail": "Database connection pool exhausted"},
    )
