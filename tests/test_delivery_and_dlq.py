import asyncio
from datetime import datetime, timedelta, timezone

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import get_session_factory
from app.models import DeliveryJob, JobStatus
from app.worker import DeliveryWorker
from mock_subscriber.app import app as subscriber_app, state as subscriber_state


def _force_due(job_id: str) -> None:
    session_factory = get_session_factory()
    db = session_factory()
    try:
        job = db.get(DeliveryJob, job_id)
        if job:
            job.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=5)
            db.commit()
    finally:
        db.close()


def test_successful_signed_delivery_verified_by_mock_subscriber(
    client: TestClient,
    test_settings: Settings,
    api_headers: dict[str, str],
):
    subscriber_state.reset()
    secret = subscriber_state.secret

    client.post(
        "/subscriptions",
        json={
            "name": "Mock Success",
            "url": "http://mock-subscriber/webhooks/success",
            "event_types": ["order.created"],
            "secret": secret,
        },
    )
    res = client.post(
        "/events",
        headers=api_headers,
        json={"event_type": "order.created", "source": "orders", "payload": {"order_id": "ord_77"}},
    )
    assert res.status_code == 202
    job_id = res.json()["job_ids"][0]

    worker = DeliveryWorker(settings=test_settings)
    transport = httpx.ASGITransport(app=subscriber_app)

    async def _run():
        async with httpx.AsyncClient(transport=transport, base_url="http://mock-subscriber") as http_client:
            return await worker.process_once(http_client=http_client)

    processed = asyncio.run(_run())
    assert processed == 1

    job = client.get(f"/jobs/{job_id}").json()
    assert job["status"] == "DELIVERED"
    assert job["attempt_count"] == 1
    assert job["last_http_status"] == 200
    assert len(job["attempts"]) == 1
    assert job["attempts"][0]["success"] is True

    assert len(subscriber_state.receipts) == 1
    receipt = subscriber_state.receipts[0]
    assert receipt["verification"]["valid"] is True
    assert receipt["http_status"] == 200


def test_flaky_endpoint_recovers_after_retry(
    client: TestClient,
    test_settings: Settings,
    api_headers: dict[str, str],
):
    subscriber_state.reset()
    client.post(
        "/subscriptions",
        json={
            "name": "Flaky Billing",
            "url": "http://mock-subscriber/webhooks/flaky",
            "event_types": ["payment.failed"],
            "secret": subscriber_state.secret,
            "max_attempts": 3,
        },
    )
    res = client.post(
        "/events",
        headers=api_headers,
        json={"event_type": "payment.failed", "source": "billing", "payload": {"payment_id": "pay_9"}},
    )
    job_id = res.json()["job_ids"][0]

    worker = DeliveryWorker(settings=test_settings)
    transport = httpx.ASGITransport(app=subscriber_app)

    async def _step():
        async with httpx.AsyncClient(transport=transport, base_url="http://mock-subscriber") as http_client:
            return await worker.process_once(http_client=http_client)

    # Attempt 1 -> 503 -> RETRYING
    assert asyncio.run(_step()) == 1
    j1 = client.get(f"/jobs/{job_id}").json()
    assert j1["status"] == "RETRYING"
    assert j1["last_http_status"] == 503

    # Attempt 2 -> 200 -> DELIVERED
    _force_due(job_id)
    assert asyncio.run(_step()) == 1
    j2 = client.get(f"/jobs/{job_id}").json()
    assert j2["status"] == "DELIVERED"
    assert j2["attempt_count"] == 2
    assert j2["last_http_status"] == 200


def test_mock_subscriber_rejects_invalid_signature_with_401():
    subscriber_state.reset()
    sub_client = TestClient(subscriber_app)
    res = sub_client.post(
        "/webhooks/success",
        headers={"X-Webhook-Signature": "t=1700000000,v1=deadbeef"},
        content=b'{"id":"evt_bad"}',
    )
    assert res.status_code == 401
    assert res.json()["verified"] is False


def test_retries_and_final_dead_letter_then_replay(
    client: TestClient,
    test_settings: Settings,
    api_headers: dict[str, str],
):
    subscriber_state.reset()
    client.post(
        "/subscriptions",
        json={
            "name": "Failing ERP",
            "url": "http://mock-subscriber/webhooks/fail",
            "event_types": ["invoice.overdue"],
            "secret": subscriber_state.secret,
            "max_attempts": 3,
        },
    )
    res = client.post(
        "/events",
        headers=api_headers,
        json={"event_type": "invoice.overdue", "source": "billing", "payload": {"invoice_id": "inv_42"}},
    )
    job_id = res.json()["job_ids"][0]

    worker = DeliveryWorker(settings=test_settings)
    transport = httpx.ASGITransport(app=subscriber_app)

    async def _step():
        async with httpx.AsyncClient(transport=transport, base_url="http://mock-subscriber") as http_client:
            return await worker.process_once(http_client=http_client)

    # Attempt 1 -> 500 -> RETRYING
    assert asyncio.run(_step()) == 1
    j1 = client.get(f"/jobs/{job_id}").json()
    assert j1["status"] == "RETRYING"
    assert j1["attempt_count"] == 1
    assert j1["last_http_status"] == 500

    # Attempt 2 -> 500 -> RETRYING
    _force_due(job_id)
    assert asyncio.run(_step()) == 1
    j2 = client.get(f"/jobs/{job_id}").json()
    assert j2["status"] == "RETRYING"
    assert j2["attempt_count"] == 2

    # Attempt 3 -> 500 -> DEAD_LETTER
    _force_due(job_id)
    assert asyncio.run(_step()) == 1
    j3 = client.get(f"/jobs/{job_id}").json()
    assert j3["status"] == "DEAD_LETTER"
    assert j3["attempt_count"] == 3
    assert j3["dead_lettered_at"] is not None
    assert len(j3["attempts"]) == 3

    dlq = client.get("/dlq").json()
    assert len(dlq) == 1
    assert dlq[0]["id"] == job_id

    # Manual replay resets status to PENDING
    replay = client.post(f"/dlq/{job_id}/replay")
    assert replay.status_code == 200
    assert replay.json()["previous_status"] == JobStatus.DEAD_LETTER.value
    assert replay.json()["new_status"] == JobStatus.PENDING.value
