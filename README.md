<p align="center">
  <img src="docs/images/hero-banner.png" alt="NotifyFlow — Event-Driven Notification & Webhook Delivery Service" width="100%" />
</p>

<h1 align="center">NotifyFlow — Event-Driven Notification &amp; Webhook Delivery Service</h1>

<p align="center">
  A production-style, event-driven webhook ingestion and delivery engine built with <strong>FastAPI</strong>, <strong>SQLAlchemy 2.0</strong>, <strong>HMAC-SHA256 signing</strong>, <strong>exponential backoff retries</strong>, and a <strong>Dead-Letter Queue (DLQ) with replay</strong>.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Security-HMAC--SHA256-22C55E" alt="HMAC-SHA256" />
  <img src="https://img.shields.io/badge/Queue-Durable%20SQL%20%2B%20DLQ-F59E0B" alt="Durable Queue" />
  <img src="https://img.shields.io/badge/Tests-20%20passed%20(89%25)-4ADE80" alt="Tests" />
  <img src="https://img.shields.io/badge/License-MIT-blue" alt="MIT License" />
</p>

---

## Key Features

- **Async Event Ingestion (`POST /events`)** — Enforces API key authentication (`X-API-Key` or `Authorization: Bearer`, `401` if missing/invalid), returns structured `400` validation errors on malformed payloads, honors `Idempotency-Key` deduplication, atomically stores events + enqueues matching delivery jobs, and returns **`202 Accepted`** immediately.
- **Flexible Subscription Routing** — Supports exact event types (`order.created`), prefix wildcards (`order.*`), middle wildcards (`payment.*.failed`), and catch-all (`*`).
- **Cryptographic Webhook Signing (HMAC-SHA256)** — Every outgoing request is signed as `X-Webhook-Signature: t=<unix_ts>,v1=<hex_digest>` over `<unix_ts>.<raw_body>` with constant-time comparison and `±300s` replay protection.
- **Durable Queue & Safe Job Claiming** — Works zero-dependency locally with SQLite (WAL mode + atomic compare-and-swap claims) and scales horizontally on PostgreSQL via `SELECT ... FOR UPDATE SKIP LOCKED`.
- **Exponential Backoff Retries + Jitter** — Automatic retry scheduling on `429`, `5xx`, non-`2xx`, timeouts, and transport errors with full attempt-by-attempt audit logging.
- **Dead-Letter Queue (DLQ) & Manual Replay** — Exhausted jobs transition cleanly to `DEAD_LETTER`, preserving every failure reason and signature for inspection and one-click replay via `POST /dlq/{job_id}/replay`.
- **Mock Subscriber Service & Live Console UIs** — Standalone receiver (`:8001/ui`) simulating `/webhooks/success`, `/webhooks/flaky` (`503 → 200`), and `/webhooks/fail` (`500 → DEAD_LETTER`), plus a real-time Queue & DLQ Dashboard (`:8000`).
- **GitHub-Ready Extras** — Postman collection & environment, GitHub Actions CI workflow, `Dockerfile`, `docker-compose.yml` (Postgres + Redis + API + Worker + Mock Subscriber), `ARCHITECTURE.md`, and `pytest` suite.

---

## Architecture

<p align="center">
  <img src="docs/images/architecture-diagram.png" alt="NotifyFlow Event-Driven Architecture Diagram" width="100%" />
</p>

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full ER diagram, atomic claim semantics, backoff formula, and production scaling path.

---

## End-to-End Flow Screenshots

### 1. Event Ingestion — `POST /events` Request & `202 Accepted` Response (Postman)

Sending an event with an `Idempotency-Key` header persists the event, matches two active subscriptions (`Orders Mock Subscriber` and `Legacy ERP Webhook`), enqueues two durable delivery jobs, and returns **`202 Accepted`** in **4 ms**.

![Event Ingestion POST /events 202 Accepted in Postman](docs/screenshots/01-event-ingestion-postman.png)

### 2. Stored Event, Subscription & Queued Delivery Jobs (Database / Queue View)

Inspecting the live SQLite tables (`events`, `subscriptions`, and `delivery_jobs`) right after event ingestion shows all **3 stored events**, **3 active subscriptions** (with masked secret previews), and **4 queued `PENDING` delivery jobs** awaiting worker pickup.

![Stored events, subscriptions, and queued delivery jobs](docs/screenshots/02-database-queue-view.png)

### 3. Successful Signed Webhook Delivery Received by Mock Subscriber (Signature Verified)

The standalone Mock Subscriber (`http://127.0.0.1:8001/ui`) receives the webhook, parses `X-Webhook-Signature: t=<ts>,v1=<digest>`, validates the timestamp replay window (`±300s`), recomputes HMAC-SHA256 over the raw bytes, confirms an exact constant-time match, and returns **`200 OK`**.

![Successful signed webhook delivery with verified HMAC-SHA256 signature](docs/screenshots/03-signed-webhook-verified.png)

### 4. Failed Delivery with Retry Attempts & Final Dead-Letter Status (Delivery Log & DLQ)

When `Legacy ERP Webhook` (`/webhooks/fail`) returns HTTP `500`, the worker executes all **3 attempts** with exponential backoff retry timestamps (`Attempt #1 → RETRY`, `Attempt #2 → RETRY`, `Attempt #3 → DEAD_LETTER`), records every attempt in `delivery_attempts`, and moves the job into the **Dead-Letter Queue** with a one-click **Replay Job** button. Notice also how `Billing Retry Service` (`/webhooks/flaky`) recovered from HTTP `503` on Attempt #1 to **`200 OK`** on Attempt #2!

![Failed delivery retry attempts and final dead-letter status](docs/screenshots/04-retry-dead-letter-log.png)

---

## Quick Start (Local — Zero External Dependencies)

### 1. Clone & Install

```bash
git clone https://github.com/titiksha-code/notifyflow-webhook-service.git
cd notifyflow-webhook-service
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Start the Mock Subscriber (Terminal 1)

```bash
uvicorn mock_subscriber.app:app --host 127.0.0.1 --port 8001 --reload
```

- Verifier UI: `http://127.0.0.1:8001/ui`
- Receipts API: `http://127.0.0.1:8001/receipts`

### 3. Start NotifyFlow API & Background Worker (Terminal 2)

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- Delivery & Queue Console: `http://127.0.0.1:8000`
- Interactive OpenAPI Docs: `http://127.0.0.1:8000/docs`

### 4. Seed Demo Subscriptions & Events (Terminal 3)

```bash
python3 scripts/seed_demo.py
```

Or run the entire flow via `curl`:

```bash
# 1. Create a subscription
curl -X POST http://127.0.0.1:8000/subscriptions \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Orders Mock Subscriber",
    "url": "http://127.0.0.1:8001/webhooks/success",
    "event_types": ["order.*"],
    "secret": "whsec_notifyflow_demo_secret_2026"
  }'

# 2. Ingest an event (returns 202 Accepted)
curl -i -X POST http://127.0.0.1:8000/events \
  -H "Content-Type: application/json" \
  -H "X-API-Key: nf_dev_api_key_2026" \
  -H "Idempotency-Key: idem-ord-90421-v1" \
  -d '{
    "event_type": "order.created",
    "source": "checkout-service",
    "payload": { "order_id": "ord_90421", "amount": 149.99, "currency": "USD" }
  }'

# 3. Inspect queue, attempts & DLQ
curl http://127.0.0.1:8000/jobs
curl http://127.0.0.1:8000/attempts
curl http://127.0.0.1:8000/dlq
```

---

## Docker Compose (PostgreSQL + Redis + Separate Worker)

```bash
docker compose up --build
```

Services started:
- `api` — FastAPI ingestion & observability API (`:8000`)
- `worker` — Dedicated background delivery worker (`python -m app.worker`)
- `mock-subscriber` — Signed webhook verifier (`:8001`)
- `postgres` — PostgreSQL 16 (`:5432`, `FOR UPDATE SKIP LOCKED`)
- `redis` — Redis 7 (`:6379`)

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Service health check & worker status |
| `GET` | `/metrics` | Live counts, delivery success rate & average latency |
| `POST` | `/subscriptions` | Register a webhook subscriber (`201 Created`) |
| `GET` | `/subscriptions` | List subscriptions (secrets masked) |
| `PATCH` | `/subscriptions/{id}` | Update URL, patterns, active flag, or `max_attempts` |
| `POST` | `/subscriptions/{id}/rotate-secret` | Rotate HMAC signing secret |
| `DELETE` | `/subscriptions/{id}` | Remove a subscription |
| `POST` | `/events` | Ingest event, enqueue matching jobs (`202 Accepted`) |
| `GET` | `/events` | List stored events |
| `GET` | `/jobs` | List delivery jobs (filter by `status`, `event_id`, `subscription_id`) |
| `GET` | `/attempts` | List delivery attempt audit logs |
| `GET` | `/dlq` | List dead-lettered jobs with full attempt history |
| `POST` | `/dlq/{job_id}/replay` | Reset a `DEAD_LETTER` job back to `PENDING` |

---

## Verifying Webhook Signatures

Every delivery includes:

```http
X-Webhook-Id: job_ebde6eef532349dc
X-Webhook-Event: order.created
X-Webhook-Event-Id: evt_f4e33c315ed14415
X-Webhook-Attempt: 1
X-Webhook-Timestamp: 1797777627
X-Webhook-Signature: t=1797777627,v1=<hex_hmac_sha256>
```

### Python Example

```python
import hashlib, hmac, time

def verify_webhook(raw_body: bytes, sig_header: str, secret: str, tolerance: int = 300) -> bool:
    parts = dict(item.split("=", 1) for item in sig_header.split(",") if "=" in item)
    ts = int(parts["t"])
    if abs(int(time.time()) - ts) > tolerance:
        return False
    signed = f"{ts}.".encode("utf-8") + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, parts["v1"])
```

### Node.js Example

```javascript
const crypto = require("crypto");

function verifyWebhook(rawBody, sigHeader, secret, toleranceSec = 300) {
  const parts = Object.fromEntries(sigHeader.split(",").map((p) => p.split("=")));
  const ts = Number(parts.t);
  if (Math.abs(Math.floor(Date.now() / 1000) - ts) > toleranceSec) return false;
  const expected = crypto
    .createHmac("sha256", secret)
    .update(`${ts}.${rawBody}`)
    .digest("hex");
  return crypto.timingSafeEqual(Buffer.from(expected), Buffer.from(parts.v1));
}
```

---

## Postman Collection

Import both files from `postman/` into Postman:
- `postman/NotifyFlow.postman_collection.json` (includes automated test assertions for `202 Accepted` and `event_id` capture)
- `postman/NotifyFlow.local.postman_environment.json`

---

## Testing and Results

All automated tests pass (`pytest`: **20 passed**, **89% coverage**):

| Test ID | Feature / Module | Test Input | Expected Result | Actual Result | Status |
|---|---|---|---|---|---|
| **TC-01** | Event ingestion | `POST /events` with valid `X-API-Key` and payload | `HTTP 202`; `event_id` returned; event stored and queued | `HTTP 202 Accepted`; `event_id` returned, event persisted in `events`, jobs enqueued as `PENDING` | Pass |
| **TC-02** | Authentication | `POST /events` with missing or invalid API key | `HTTP 401`; no event stored | `HTTP 401 Unauthorized`; `events` table unchanged (`0` rows stored) | Pass |
| **TC-03** | Payload validation | `POST /events` without `event_type` field | `HTTP 400` with validation error details | `HTTP 400 Bad Request`; `{"error":"validation_error","details":[{"field":"event_type",...}]}` | Pass |
| **TC-04** | Idempotency | Same `Idempotency-Key` submitted twice | Second request returns original event; no duplicate delivery | `HTTP 202` with identical `event_id`, `idempotent_replay: true`, `enqueued_jobs: 0` | Pass |
| **TC-05** | Signed delivery | Valid event delivered to `/webhooks/success` | `HTTP 200`; HMAC-SHA256 signature verified | `HTTP 200 OK`; `X-Webhook-Signature` digest matched in constant time within `±300s` | Pass |
| **TC-06** | Signature security | Tampered signature sent to `/webhooks/success` | `HTTP 401`; delivery rejected | `HTTP 401 Unauthorized`; `verified: false` returned | Pass |
| **TC-07** | Retry recovery | Event delivered to `/webhooks/flaky` | `HTTP 503` retry then `HTTP 200` delivered | Attempt #1 `HTTP 503` → `RETRYING`; Attempt #2 `HTTP 200` → `DELIVERED` | Pass |
| **TC-08** | Dead-letter & replay | Event delivered to `/webhooks/fail` (3× `HTTP 500`) | Moves to `DEAD_LETTER`; replay resets to `PENDING` | 3 failed attempts logged; `status = DEAD_LETTER`; `POST /dlq/{id}/replay` resets to `PENDING` | Pass |

```bash
# Run unit & integration tests with coverage
pytest --cov=app --cov=mock_subscriber --cov-report=term-missing

# Regenerate README architecture & banner images
python3 scripts/generate_diagrams.py

# Re-run live demo and capture all 4 screenshots via headless Chrome
python3 scripts/capture_screenshots.py
```

---

## Project Structure

```text
├── .github/workflows/ci.yml        # GitHub Actions CI (Python 3.11–3.13 + pytest)
├── app/
│   ├── config.py                   # Pydantic environment settings
│   ├── database.py                 # SQLAlchemy engine (SQLite WAL / PostgreSQL)
│   ├── models.py                   # Event, Subscription, DeliveryJob, DeliveryAttempt
│   ├── schemas.py                  # Request/response contracts
│   ├── security.py                 # HMAC-SHA256 signing, verification & masking
│   ├── matching.py                 # Exact & wildcard event-type routing
│   ├── queue.py                    # Atomic job claim & exponential backoff + jitter
│   ├── worker.py                   # Async webhook delivery engine & DLQ transitions
│   ├── main.py                     # FastAPI server & dashboard routes
│   └── static/dashboard.html       # Live Queue, Delivery Log & DLQ console UI
├── mock_subscriber/
│   ├── app.py                      # Standalone receiver (/success, /flaky, /fail)
│   └── static/subscriber.html      # Live HMAC-SHA256 verification inspector UI
├── postman/                        # Postman v2.1 collection & local environment
├── scripts/
│   ├── seed_demo.py                # Seed subscriptions & sample events
│   ├── generate_diagrams.py        # Render hero banner & architecture PNGs
│   └── capture_screenshots.py      # Run live demo & capture all 4 screenshots
├── docs/
│   ├── images/                     # hero-banner.png, architecture-diagram.png
│   └── screenshots/                # All 4 captured workflow screenshots
├── tests/                          # Unit & integration test suite
├── ARCHITECTURE.md
├── CONTRIBUTING.md
├── SECURITY.md
├── Dockerfile
├── docker-compose.yml
├── Makefile
└── LICENSE
```

---

## License

Licensed under the [MIT License](LICENSE).
