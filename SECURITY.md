# Security Policy

## Event Ingestion Authentication

- `POST /events` requires a valid API key via `X-API-Key: <key>` or `Authorization: Bearer <key>` (configurable via `REQUIRE_API_KEY` and `INGEST_API_KEY` in `.env`).
- Keys are validated using constant-time comparison (`hmac.compare_digest`). Missing or invalid keys return **`HTTP 401 Unauthorized`** with no event stored.
- Validation failures (e.g., missing `event_type`) return **`HTTP 400 Bad Request`** with structured field details.

## Webhook Signing & Verification

NotifyFlow signs every outgoing webhook request using **HMAC-SHA256**:

- Signed payload: `<unix_timestamp>.<exact_raw_request_body>`
- Header: `X-Webhook-Signature: t=<unix_timestamp>,v1=<hex_digest>`
- Comparison: constant-time (`hmac.compare_digest` / `crypto.timingSafeEqual`)
- Replay protection: receivers should reject timestamps older or newer than `±300s` (5 minutes).

## Secret Handling

- Signing secrets are masked in all read endpoints (`GET /subscriptions`, `GET /subscriptions/{id}`).
- Rotate compromised secrets immediately via `POST /subscriptions/{id}/rotate-secret`.
- Never commit `.env` files or production signing secrets to version control.

## Reporting a Vulnerability

Please open a private security advisory on GitHub instead of filing a public issue with exploit details.
