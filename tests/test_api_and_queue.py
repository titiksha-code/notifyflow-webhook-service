from fastapi.testclient import TestClient


def test_health_and_empty_metrics(client: TestClient):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "healthy"

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert metrics.json()["total_events"] == 0
    assert metrics.json()["active_subscriptions"] == 0


def test_subscription_crud_and_secret_rotation(client: TestClient):
    created = client.post(
        "/subscriptions",
        json={
            "name": "Orders Receiver",
            "url": "https://example.com/webhooks",
            "event_types": ["order.*", "order.*"],
            "max_attempts": 4,
        },
    )
    assert created.status_code == 201
    sub = created.json()
    assert sub["event_types"] == ["order.*"]
    assert "..." in sub["secret_preview"]

    patched = client.patch(f"/subscriptions/{sub['id']}", json={"is_active": False})
    assert patched.status_code == 200
    assert patched.json()["is_active"] is False

    rotated = client.post(f"/subscriptions/{sub['id']}/rotate-secret")
    assert rotated.status_code == 200
    assert rotated.json()["secret"].startswith("whsec_")

    deleted = client.delete(f"/subscriptions/{sub['id']}")
    assert deleted.status_code == 204
    assert client.get(f"/subscriptions/{sub['id']}").status_code == 404


def test_event_ingestion_returns_202_and_enqueues_matching_jobs(client: TestClient):
    client.post(
        "/subscriptions",
        json={"name": "Order Sub", "url": "http://localhost:8001/webhooks/success", "event_types": ["order.*"]},
    )
    client.post(
        "/subscriptions",
        json={"name": "Payment Sub", "url": "http://localhost:8001/webhooks/success", "event_types": ["payment.*"]},
    )
    client.post(
        "/subscriptions",
        json={"name": "Paused Sub", "url": "http://localhost:8001/webhooks/success", "event_types": ["*"], "is_active": False},
    )

    res = client.post(
        "/events",
        headers={"Idempotency-Key": "idem-order-123"},
        json={
            "event_type": "order.created",
            "source": "checkout-api",
            "payload": {"order_id": "ord_123", "amount": 49.95, "currency": "USD"},
        },
    )
    assert res.status_code == 202
    body = res.json()
    assert body["status"] == "accepted"
    assert body["idempotent_replay"] is False
    assert body["matched_subscriptions"] == 1
    assert body["enqueued_jobs"] == 1
    assert len(body["job_ids"]) == 1

    # Idempotent replay returns same event_id with 0 newly enqueued jobs
    replay = client.post(
        "/events",
        headers={"Idempotency-Key": "idem-order-123"},
        json={
            "event_type": "order.created",
            "source": "checkout-api",
            "payload": {"order_id": "ord_123", "amount": 49.95, "currency": "USD"},
        },
    )
    assert replay.status_code == 202
    assert replay.json()["event_id"] == body["event_id"]
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["enqueued_jobs"] == 0

    jobs = client.get("/jobs").json()
    assert len(jobs) == 1
    assert jobs[0]["status"] == "PENDING"
    assert jobs[0]["attempt_count"] == 0
