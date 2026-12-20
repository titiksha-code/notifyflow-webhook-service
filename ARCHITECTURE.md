# Architecture — NotifyFlow

NotifyFlow is an event-driven notification and webhook delivery engine designed around **at-least-once delivery**, **cryptographic authenticity**, **transactional durability**, and **operational observability**.

## High-Level Flow

![NotifyFlow Architecture Diagram](docs/images/architecture-diagram.png)

1. **Event Ingestion (`POST /events`)**
   - Validates incoming event schema (`event_type`, `source`, `payload`, optional `metadata` and `occurred_at`).
   - Checks optional `Idempotency-Key` header (or `idempotency_key` body field). Duplicate keys return `202 Accepted` with `idempotent_replay: true` and `enqueued_jobs: 0`.
   - Inside a **single atomic database transaction**:
     - Persists the immutable event in `events`.
     - Matches all active subscriptions using exact, prefix wildcard (`order.*`), middle wildcard (`payment.*.failed`), or global wildcard (`*`) matching.
     - Inserts durable delivery jobs in `delivery_jobs` with `status = PENDING`.
   - Responds immediately with **`202 Accepted`**, keeping ingestion latency low and decoupled from slow or failing downstream webhooks.

2. **Durable Queue & Atomic Claiming**
   - Default local mode uses **SQLite with WAL mode**, `busy_timeout`, and optimistic compare-and-swap status transitions (`PENDING`/`RETRYING` → `IN_PROGRESS`).
   - Production PostgreSQL mode uses **`SELECT ... FOR UPDATE SKIP LOCKED`**, allowing horizontal scaling of multiple delivery worker replicas without double-claiming jobs.

3. **Signed Webhook Delivery (`app/worker.py`)**
   - Serializes the event envelope canonically (`sort_keys=True, separators=(",", ":")`).
   - Computes **HMAC-SHA256** over `f"{unix_timestamp}.{raw_body}"` using the subscription's unique `whsec_...` secret.
   - Sends HTTP `POST` with:
     - `X-Webhook-Signature: t=<unix_ts>,v1=<hex_digest>`
     - `X-Webhook-Timestamp: <unix_ts>`
     - `X-Webhook-Event: <event_type>`
     - `X-Webhook-Event-Id: <event_id>`
     - `X-Webhook-Id: <job_id>`
     - `X-Webhook-Attempt: <attempt_number>`

4. **Retry Policy with Exponential Backoff & Jitter**
   - Any `429`, `5xx`, non-`2xx`, timeout, or connection error is treated as a failed attempt.
   - Backoff delay formula:

     $$\text{delay}(n) = \min\Big(\text{max\_delay},\; \text{base\_delay} \cdot 2^{n-1}\Big) \cdot (1 \pm j)$$

     where $n$ is the attempt number (starting at 1) and $j$ is bounded jitter (default `±15%`) to prevent thundering herds.
   - Every attempt is recorded immutably in `delivery_attempts` with status code, response snippet, latency (ms), signature header, error message, and next scheduled retry timestamp.

5. **Dead-Letter Queue (DLQ) & Manual Replay**
   - When `attempt_count >= max_attempts`, the job transitions to `status = DEAD_LETTER` and records `dead_lettered_at`.
   - Operators can inspect failed attempts via `GET /dlq` (or the **Delivery Log & DLQ** dashboard tab) and trigger safe redelivery via `POST /dlq/{job_id}/replay`.

## Data Model

```mermaid
erDiagram
    SUBSCRIPTIONS ||--o{ DELIVERY_JOBS : receives
    EVENTS ||--o{ DELIVERY_JOBS : triggers
    DELIVERY_JOBS ||--o{ DELIVERY_ATTEMPTS : records

    SUBSCRIPTIONS {
        string id PK
        string name
        string url
        json event_types
        string secret
        json custom_headers
        bool is_active
        int max_attempts
        datetime created_at
    }

    EVENTS {
        string id PK
        string event_type
        string source
        string idempotency_key UK
        json payload
        json metadata
        datetime occurred_at
        datetime ingested_at
    }

    DELIVERY_JOBS {
        string id PK
        string event_id FK
        string subscription_id FK
        enum status
        int attempt_count
        int max_attempts
        datetime next_attempt_at
        int last_http_status
        text last_error
        datetime delivered_at
        datetime dead_lettered_at
    }

    DELIVERY_ATTEMPTS {
        string id PK
        string job_id FK
        int attempt_number
        string target_url
        string request_signature
        int request_timestamp
        int response_status
        int latency_ms
        bool success
        text error_message
        datetime next_retry_at
        datetime attempted_at
    }
```

## Scaling Path

| Layer | Local Dev (Zero Deps) | Production Deployment |
|---|---|---|
| Database | SQLite (WAL mode) | PostgreSQL 16 (`FOR UPDATE SKIP LOCKED`) |
| Queue / Broker | `delivery_jobs` table | Redis Streams / Kafka / RabbitMQ + DB outbox |
| Workers | Embedded async task | Horizontally scaled `python -m app.worker` pods |
| Secret Storage | `.env` / DB | Vault / AWS Secrets Manager / KMS envelope encryption |
| Observability | Built-in console + `/metrics` | Prometheus + Grafana + OpenTelemetry traces |
