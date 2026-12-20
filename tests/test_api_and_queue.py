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

    listed = client.get("/subscriptions")
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    patched = client.patch(f"/subscriptions/{sub['id']}", json={"is_active": False})
    assert patched.status_code == 200
    assert patched.json()["is_active"] is False

    rotated = client.post(f"/subscriptions/{sub['id']}/rotate-secret")
    assert rotated.status_code == 200
    assert rotated.json()["secret"].startswith("whsec_")

    deleted = client.delete(f"/subscriptions/{sub['id']}")
    assert deleted.status_code == 204
    assert client.get(f"/subscriptions/{sub['id']}").status_code == 404


def test_tc02_missing_and_invalid_api_key_returns_401(client: TestClient):
    payload = {
        "event_type": "order.created",
        "source": "checkout-api",
        "payload": {"order_id": "ord_unauth"},
    }
    res_missing = client.post("/events", json=payload)
    assert res_missing.status_code == 401
    assert "api key" in res_missing.json()["detail"].lower()

    res_invalid = client.post("/events", headers={"X-API-Key": "wrong_key"}, json=payload)
    assert res_invalid.status_code == 401

    assert client.get("/events").json() == []


def test_tc03_missing_event_type_returns_400_with_details(
    client: TestClient,
    api_headers: dict[str, str],
):
    res = client.post(
        "/events",
        headers=api_headers,
        json={"source": "checkout-api", "payload": {"order_id": "ord_invalid"}},
    )
    assert res.status_code == 400
    body = res.json()
    assert body["error"] == "validation_error"
    assert any(d["field"] == "event_type" for d in body["details"])
    assert client.get("/events").json() == []


def test_tc01_and_tc04_ingestion_202_and_idempotency(
    client: TestClient,
    api_headers: dict[str, str],
):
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

    headers = {**api_headers, "Idempotency-Key": "idem-order-123"}
    res = client.post(
        "/events",
        headers=headers,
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

    # Bearer token auth also works on idempotent replay
    bearer_headers = {
        "Authorization": f"Bearer {api_headers['X-API-Key']}",
        "Idempotency-Key": "idem-order-123",
    }
    replay = client.post(
        "/events",
        headers=bearer_headers,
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

    fetched = client.get(f"/events/{body['event_id']}")
    assert fetched.status_code == 200
    assert fetched.json()["job_count"] == 1

    jobs = client.get("/jobs").json()
    assert len(jobs) == 1
    assert jobs[0]["status"] == "PENDING"
    assert jobs[0]["attempt_count"] == 0
