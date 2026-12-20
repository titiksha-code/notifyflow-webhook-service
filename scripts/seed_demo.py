"""Seed realistic subscriptions and events against a running NotifyFlow + Mock Subscriber."""

import os
import httpx

API_URL = os.getenv("NOTIFYFLOW_API_URL", "http://127.0.0.1:8000")
SUB_URL = os.getenv("MOCK_SUBSCRIBER_URL", "http://127.0.0.1:8001")
API_KEY = os.getenv("INGEST_API_KEY", "nf_dev_api_key_2026")
SECRET = os.getenv("MOCK_SUBSCRIBER_SECRET", "whsec_notifyflow_demo_secret_2026")


def seed() -> None:
    with httpx.Client(timeout=10.0) as client:
        subs = [
            {
                "name": "Orders Mock Subscriber",
                "url": f"{SUB_URL}/webhooks/success",
                "event_types": ["order.*", "payment.succeeded"],
                "secret": SECRET,
                "max_attempts": 3,
            },
            {
                "name": "Billing Flaky Endpoint",
                "url": f"{SUB_URL}/webhooks/flaky",
                "event_types": ["payment.failed"],
                "secret": SECRET,
                "max_attempts": 3,
            },
            {
                "name": "Legacy ERP Webhook",
                "url": f"{SUB_URL}/webhooks/fail",
                "event_types": ["order.created"],
                "secret": SECRET,
                "max_attempts": 3,
            },
        ]

        print("Creating subscriptions...")
        for s in subs:
            r = client.post(f"{API_URL}/subscriptions", json=s)
            r.raise_for_status()
            print(f"  + {s['name']} -> {r.json()['id']}")

        events = [
            {
                "idem": "idem-ord-90421-v1",
                "body": {
                    "event_type": "order.created",
                    "source": "checkout-service",
                    "payload": {
                        "order_id": "ord_90421",
                        "customer_id": "cus_44812",
                        "amount": 149.99,
                        "currency": "USD",
                        "items": [{"sku": "PRO-ANNUAL", "qty": 1, "price": 149.99}],
                    },
                    "metadata": {"region": "us-east-1", "trace_id": "tr_8c91a4f02b11"},
                },
            },
            {
                "idem": "idem-pay-77810-v1",
                "body": {
                    "event_type": "payment.succeeded",
                    "source": "payments-service",
                    "payload": {
                        "payment_id": "pay_77810",
                        "order_id": "ord_90421",
                        "amount": 149.99,
                        "currency": "USD",
                        "provider": "stripe",
                    },
                    "metadata": {"region": "us-east-1"},
                },
            },
            {
                "idem": "idem-pay-fail-3302-v1",
                "body": {
                    "event_type": "payment.failed",
                    "source": "payments-service",
                    "payload": {
                        "payment_id": "pay_3302",
                        "invoice_id": "inv_2041",
                        "amount": 79.00,
                        "currency": "USD",
                        "reason": "card_declined",
                    },
                    "metadata": {"retry_policy": "exponential"},
                },
            },
        ]

        print("Ingesting events...")
        for e in events:
            r = client.post(
                f"{API_URL}/events",
                headers={"X-API-Key": API_KEY, "Idempotency-Key": e["idem"]},
                json=e["body"],
            )
            r.raise_for_status()
            data = r.json()
            print(f"  -> {r.status_code} {data['event_type']} event_id={data['event_id']} jobs={data['enqueued_jobs']}")

    print("Done! Open http://127.0.0.1:8000 and http://127.0.0.1:8001/ui")


if __name__ == "__main__":
    seed()
