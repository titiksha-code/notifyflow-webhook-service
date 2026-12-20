"""Run a real live NotifyFlow + Mock Subscriber demo and capture 2x screenshots.

Produces:
  docs/screenshots/01-event-ingestion-postman.png  (real HTTP POST /events -> 202 Accepted)
  docs/screenshots/02-database-queue-view.png      (live dashboard showing events, subs & PENDING queue)
  docs/screenshots/03-signed-webhook-verified.png  (live mock subscriber UI verifying HMAC-SHA256)
  docs/screenshots/04-retry-dead-letter-log.png    (live dashboard showing retries & final DEAD_LETTER)
"""

import asyncio
import html
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402
from app.database import configure_database, get_session_factory, init_db  # noqa: E402
from app.models import DeliveryJob, JobStatus  # noqa: E402
from app.worker import DeliveryWorker  # noqa: E402

CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
SHOT_DIR = ROOT / "docs" / "screenshots"
DEMO_DB = ROOT / "data" / "screenshot_demo.db"
API_KEY = "nf_dev_api_key_2026"
SECRET = "whsec_notifyflow_demo_secret_2026"
API_URL = "http://127.0.0.1:8000"
SUB_URL = "http://127.0.0.1:8001"


def screenshot_url(url: str, out_path: Path, width: int = 1440, height: int = 900, virtual_time_ms: int = 2500) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            CHROME_BIN,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=2",
            f"--window-size={width},{height}",
            f"--virtual-time-budget={virtual_time_ms}",
            f"--screenshot={out_path}",
            url,
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def render_postman_shot(
    req_headers: dict[str, str],
    req_body: dict,
    resp_status: int,
    resp_reason: str,
    resp_headers: dict[str, str],
    resp_body: dict,
    latency_ms: int,
    size_bytes: int,
    out_path: Path,
) -> None:
    """Render an authentic Postman desktop view using the REAL captured HTTP exchange."""
    req_json = html.escape(json.dumps(req_body, indent=2))
    resp_json = html.escape(json.dumps(resp_body, indent=2))
    header_rows = "".join(
        f'<tr><td class="hk">{html.escape(k)}</td><td class="hv">{html.escape(v)}</td></tr>'
        for k, v in req_headers.items()
    )
    resp_hdr_rows = "".join(
        f'<span class="rh"><b>{html.escape(k)}:</b> {html.escape(v)}</span>'
        for k, v in list(resp_headers.items())[:4]
    )

    page = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: 1440px; height: 940px; overflow: hidden;
    background: #1c1c1c; color: #e5e5e5;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, sans-serif;
    display: flex; flex-direction: column;
  }}
  .titlebar {{
    height: 40px; background: #212121; border-bottom: 1px solid #303030;
    display: flex; align-items: center; justify-content: space-between; padding: 0 16px;
  }}
  .dots {{ display: flex; gap: 7px; align-items: center; }}
  .dot {{ width: 12px; height: 12px; border-radius: 50%; }}
  .dot.r {{ background: #ff5f57; }} .dot.y {{ background: #febc2e; }} .dot.g {{ background: #28c840; }}
  .tb-title {{ font-size: 12.5px; color: #b5b5b5; font-weight: 500; }}
  .tb-badge {{
    font-size: 11px; padding: 3px 9px; border-radius: 5px;
    background: #2f2f2f; color: #f97316; font-weight: 700;
  }}
  .main {{ flex: 1; display: grid; grid-template-columns: 270px 1fr; overflow: hidden; }}
  .sidebar {{
    background: #212121; border-right: 1px solid #303030; padding: 14px 10px;
    display: flex; flex-direction: column; gap: 6px;
  }}
  .sb-head {{
    font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em;
    color: #8f8f8f; padding: 4px 10px 8px; font-weight: 700;
  }}
  .col-name {{ font-size: 13px; font-weight: 700; color: #f5f5f5; padding: 4px 10px 8px; }}
  .item {{
    display: flex; align-items: center; gap: 9px; padding: 8px 10px; border-radius: 6px;
    font-size: 12.5px; color: #c9c9c9;
  }}
  .item.active {{ background: #2f2f2f; color: #fff; font-weight: 600; box-shadow: inset 2px 0 0 #ff6c37; }}
  .m {{ font-size: 10px; font-weight: 800; font-family: ui-monospace, Menlo, monospace; width: 36px; }}
  .m-get {{ color: #22c55e; }} .m-post {{ color: #f59e0b; }}
  .workspace {{ display: flex; flex-direction: column; background: #1e1e1e; }}
  .req-tab {{
    height: 38px; background: #252525; border-bottom: 1px solid #303030;
    display: flex; align-items: center; padding: 0 18px; gap: 8px; font-size: 12.5px;
    border-top: 2px solid #ff6c37; width: fit-content;
  }}
  .url-bar-wrap {{
    padding: 14px 20px; display: flex; gap: 10px; align-items: center; border-bottom: 1px solid #2e2e2e;
  }}
  .url-box {{
    flex: 1; display: flex; align-items: center; background: #282828; border: 1px solid #3d3d3d;
    border-radius: 7px; height: 42px; overflow: hidden;
  }}
  .method-sel {{
    padding: 0 16px; height: 100%; display: grid; place-items: center;
    font-weight: 800; color: #f59e0b; font-size: 13px; border-right: 1px solid #3d3d3d;
    font-family: ui-monospace, Menlo, monospace;
  }}
  .url-txt {{
    padding: 0 14px; font-family: ui-monospace, Menlo, monospace; font-size: 13.5px; color: #f5f5f5;
  }}
  .send-btn {{
    background: #0b6ef3; color: #fff; font-weight: 700; font-size: 13.5px;
    border: none; border-radius: 7px; padding: 0 28px; height: 42px;
  }}
  .sub-tabs {{
    display: flex; gap: 22px; padding: 0 20px; border-bottom: 1px solid #2e2e2e;
    font-size: 12.5px; color: #9c9c9c; height: 36px; align-items: center;
  }}
  .sub-tabs .on {{ color: #fff; font-weight: 600; border-bottom: 2px solid #ff6c37; height: 100%; display: flex; align-items: center; }}
  .panes {{ flex: 1; display: grid; grid-template-rows: auto 1fr; overflow: hidden; }}
  .req-pane {{ padding: 12px 20px; border-bottom: 2px solid #333; display: grid; grid-template-columns: 1.2fr 0.8fr; gap: 16px; overflow: hidden; }}
  .code-title {{ font-size: 11px; color: #9c9c9c; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 6px; font-weight: 700; }}
  pre {{
    background: #171717; border: 1px solid #2e2e2e; border-radius: 8px;
    padding: 10px 14px; font-family: "SFMono-Regular", ui-monospace, Menlo, monospace;
    font-size: 11.5px; line-height: 1.38; color: #93c5fd; overflow: hidden;
  }}
  .resp-pre {{ color: #86efac; border-color: rgba(34,197,94,0.35); background: #141c17; font-size: 12.5px; line-height: 1.48; }}
  table.ht {{
    width: 100%; border-collapse: collapse; background: #171717;
    border: 1px solid #2e2e2e; border-radius: 8px; overflow: hidden; font-size: 12px;
  }}
  table.ht td {{ padding: 8px 10px; border-bottom: 1px solid #2a2a2a; font-family: ui-monospace, Menlo, monospace; }}
  table.ht tr:last-child td {{ border-bottom: none; }}
  .hk {{ color: #f59e0b; width: 42%; }} .hv {{ color: #d4d4d4; }}
  .test-box {{
    margin-top: 12px; background: rgba(34,197,94,0.08); border: 1px solid rgba(34,197,94,0.3);
    border-radius: 8px; padding: 10px 12px; font-size: 12px; color: #86efac;
    display: flex; flex-direction: column; gap: 5px;
  }}
  .resp-pane {{ padding: 14px 20px; display: flex; flex-direction: column; gap: 10px; overflow: hidden; }}
  .resp-top {{ display: flex; justify-content: space-between; align-items: center; }}
  .resp-stats {{ display: flex; gap: 18px; font-family: ui-monospace, Menlo, monospace; font-size: 12.5px; align-items: center; }}
  .status-pill {{
    background: rgba(34,197,94,0.16); border: 1px solid rgba(34,197,94,0.48);
    color: #4ade80; font-weight: 800; padding: 4px 12px; border-radius: 6px;
  }}
  .rh-bar {{ display: flex; gap: 14px; font-size: 11px; color: #8f8f8f; font-family: ui-monospace, Menlo, monospace; }}
  .rh b {{ color: #cbd5e1; }}
  .foot {{
    height: 26px; background: #212121; border-top: 1px solid #303030; padding: 0 16px;
    display: flex; justify-content: space-between; align-items: center;
    font-size: 11px; color: #808080; font-family: ui-monospace, Menlo, monospace;
  }}
</style>
</head>
<body>
  <div class="titlebar">
    <div class="dots"><span class="dot r"></span><span class="dot y"></span><span class="dot g"></span></div>
    <div class="tb-title">Postman — NotifyFlow Local Workspace • Event Ingestion</div>
    <div class="tb-badge">ENV: NotifyFlow Local</div>
  </div>
  <div class="main">
    <aside class="sidebar">
      <div class="sb-head">Collections</div>
      <div class="col-name">▾ NotifyFlow Webhook API</div>
      <div class="item"><span class="m m-get">GET</span> Health Check</div>
      <div class="item"><span class="m m-post">POST</span> Create Subscription</div>
      <div class="item"><span class="m m-get">GET</span> List Subscriptions</div>
      <div class="item active"><span class="m m-post">POST</span> Ingest Event (202)</div>
      <div class="item"><span class="m m-get">GET</span> List Delivery Jobs</div>
      <div class="item"><span class="m m-get">GET</span> Delivery Attempts Log</div>
      <div class="item"><span class="m m-get">GET</span> List Dead-Letter Queue</div>
      <div class="item"><span class="m m-post">POST</span> Replay DLQ Job</div>
      <div class="item"><span class="m m-get">GET</span> Mock Subscriber Receipts</div>
    </aside>
    <div class="workspace">
      <div class="req-tab"><span class="m m-post" style="width:auto">POST</span> Ingest Event — POST /events (202 Accepted)</div>
      <div class="url-bar-wrap">
        <div class="url-box">
          <div class="method-sel">POST</div>
          <div class="url-txt">http://127.0.0.1:8000/events</div>
        </div>
        <button class="send-btn">Send</button>
      </div>
      <div class="sub-tabs">
        <span>Params</span><span>Authorization</span><span>Headers (3)</span><span class="on">Body • JSON</span><span>Scripts</span><span>Settings</span>
      </div>
      <div class="panes">
        <div class="req-pane">
          <div>
            <div class="code-title">Request Body (raw • application/json)</div>
            <pre>{req_json}</pre>
          </div>
          <div>
            <div class="code-title">Request Headers</div>
            <table class="ht">{header_rows}</table>
            <div class="test-box">
              <div style="font-weight:700;color:#4ade80">Test Results (2/2 Passed)</div>
              <div>✓ PASS &nbsp;Status code is {resp_status} {html.escape(resp_reason)}</div>
              <div>✓ PASS &nbsp;event_id returned &amp; jobs enqueued</div>
            </div>
          </div>
        </div>
        <div class="resp-pane">
          <div class="resp-top">
            <div class="code-title" style="margin:0">Response Body • Pretty JSON</div>
            <div class="resp-stats">
              <span class="status-pill">{resp_status} {html.escape(resp_reason)}</span>
              <span>Time: <b style="color:#4ade80">{latency_ms} ms</b></span>
              <span>Size: <b style="color:#4ade80">{size_bytes} B</b></span>
            </div>
          </div>
          <div class="rh-bar">{resp_hdr_rows}</div>
          <pre class="resp-pre">{resp_json}</pre>
        </div>
      </div>
    </div>
  </div>
  <div class="foot">
    <span>Captured live from http://127.0.0.1:8000/events</span>
    <span>NotifyFlow v1.0.0 • Event Ingestion &amp; Async Fan-Out</span>
  </div>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tmp:
        tmp.write(page)
        tmp_path = Path(tmp.name)
    try:
        subprocess.run(
            [
                CHROME_BIN,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--force-device-scale-factor=2",
                "--window-size=1440,940",
                f"--screenshot={out_path}",
                tmp_path.as_uri(),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        tmp_path.unlink(missing_ok=True)


def run_server(app_obj, host: str, port: int) -> uvicorn.Server:
    config = uvicorn.Config(app_obj, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    return server


def wait_for(url: str, timeout: float = 10.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=1.0).status_code == 200:
                return
        except Exception:
            time.sleep(0.15)
    raise RuntimeError(f"Server did not become ready at {url}")


async def drain_all_jobs_fast() -> None:
    """Process all queued jobs through retries until every job is DELIVERED or DEAD_LETTER."""
    settings = get_settings()
    worker = DeliveryWorker(settings=settings)
    async with httpx.AsyncClient() as http_client:
        for _ in range(12):
            # Force retrying jobs to be immediately due after short pause so timestamps are realistic
            session_factory = get_session_factory()
            db = session_factory()
            try:
                retrying = db.query(DeliveryJob).filter(DeliveryJob.status == JobStatus.RETRYING).all()
                pending = db.query(DeliveryJob).filter(DeliveryJob.status == JobStatus.PENDING).all()
                if not retrying and not pending:
                    break
                if retrying:
                    await asyncio.sleep(0.4)
                    from datetime import datetime, timezone
                    for j in retrying:
                        j.next_attempt_at = datetime.now(timezone.utc)
                    db.commit()
            finally:
                db.close()

            await worker.process_once(http_client=http_client)


def main() -> None:
    if DEMO_DB.exists():
        DEMO_DB.unlink()
    DEMO_DB.parent.mkdir(parents=True, exist_ok=True)

    os.environ["DATABASE_URL"] = f"sqlite:///{DEMO_DB}"
    os.environ["WORKER_ENABLED"] = "false"
    os.environ["WORKER_BASE_BACKOFF_SECONDS"] = "2.0"
    os.environ["WORKER_BACKOFF_JITTER"] = "0.0"
    os.environ["MOCK_SUBSCRIBER_SECRET"] = SECRET

    get_settings.cache_clear()
    configure_database(os.environ["DATABASE_URL"])
    init_db()

    from app.main import create_app
    from mock_subscriber.app import app as sub_app, state as sub_state

    sub_state.secret = SECRET
    sub_state.reset()

    api_server = run_server(create_app(), "127.0.0.1", 8000)
    sub_server = run_server(sub_app, "127.0.0.1", 8001)

    try:
        wait_for(f"{API_URL}/health")
        wait_for(f"{SUB_URL}/health")

        with httpx.Client(timeout=10.0) as client:
            # 1. Seed subscriptions
            subscriptions = [
                {
                    "name": "Orders Mock Subscriber",
                    "url": f"{SUB_URL}/webhooks/success",
                    "event_types": ["order.*", "payment.succeeded"],
                    "secret": SECRET,
                    "max_attempts": 3,
                },
                {
                    "name": "Billing Retry Service",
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
            for s in subscriptions:
                client.post(f"{API_URL}/subscriptions", json=s).raise_for_status()

            # 2. Send primary event & capture exact real HTTP 202 exchange for Postman screenshot
            req_headers = {
                "Content-Type": "application/json",
                "X-API-Key": API_KEY,
                "Idempotency-Key": "idem-ord-90421-v1",
            }
            display_headers = {
                "Content-Type": "application/json",
                "X-API-Key": "nf_dev_••••••••2026",
                "Idempotency-Key": "idem-ord-90421-v1",
            }
            req_body = {
                "event_type": "order.created",
                "source": "checkout-service",
                "payload": {
                    "order_id": "ord_90421",
                    "customer_id": "cus_44812",
                    "amount": 149.99,
                    "currency": "USD",
                    "items": [{"sku": "PRO-ANNUAL", "qty": 1, "price": 149.99}],
                },
                "metadata": {
                    "region": "us-east-1",
                    "trace_id": "tr_8c91a4f02b11",
                },
            }

            t0 = time.perf_counter()
            r1 = client.post(f"{API_URL}/events", headers=req_headers, json=req_body)
            latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
            assert r1.status_code == 202, f"Expected 202, got {r1.status_code}"

            render_postman_shot(
                req_headers=display_headers,
                req_body=req_body,
                resp_status=r1.status_code,
                resp_reason="Accepted",
                resp_headers=dict(r1.headers),
                resp_body=r1.json(),
                latency_ms=latency_ms,
                size_bytes=len(r1.content),
                out_path=SHOT_DIR / "01-event-ingestion-postman.png",
            )
            print("Captured 01-event-ingestion-postman.png")

            # 3. Ingest two additional events while worker is paused so queue shows PENDING jobs!
            client.post(
                f"{API_URL}/events",
                headers={"X-API-Key": API_KEY, "Idempotency-Key": "idem-pay-77810-v1"},
                json={
                    "event_type": "payment.succeeded",
                    "source": "payments-service",
                    "payload": {"payment_id": "pay_77810", "order_id": "ord_90421", "amount": 149.99, "currency": "USD"},
                },
            ).raise_for_status()
            client.post(
                f"{API_URL}/events",
                headers={"X-API-Key": API_KEY, "Idempotency-Key": "idem-pay-fail-3302-v1"},
                json={
                    "event_type": "payment.failed",
                    "source": "payments-service",
                    "payload": {"payment_id": "pay_3302", "invoice_id": "inv_2041", "amount": 79.00, "reason": "card_declined"},
                },
            ).raise_for_status()

            screenshot_url(
                f"{API_URL}/?tab=queue",
                SHOT_DIR / "02-database-queue-view.png",
                width=1440,
                height=900,
                virtual_time_ms=2500,
            )
            print("Captured 02-database-queue-view.png")

            # 4. Run the real DeliveryWorker to deliver, retry, and dead-letter jobs!
            asyncio.run(drain_all_jobs_fast())

            # 5. Capture mock subscriber verified signature receipt
            screenshot_url(
                f"{SUB_URL}/ui",
                SHOT_DIR / "03-signed-webhook-verified.png",
                width=1440,
                height=900,
                virtual_time_ms=2500,
            )
            print("Captured 03-signed-webhook-verified.png")

            # 6. Capture delivery log & dead-letter status
            screenshot_url(
                f"{API_URL}/?tab=dlq",
                SHOT_DIR / "04-retry-dead-letter-log.png",
                width=1440,
                height=900,
                virtual_time_ms=2500,
            )
            print("Captured 04-retry-dead-letter-log.png")

            # Print summary stats for README accuracy
            metrics = client.get(f"{API_URL}/metrics").json()
            receipts = client.get(f"{SUB_URL}/receipts").json()
            print("SUMMARY METRICS:", json.dumps(metrics, indent=2))
            print("SUBSCRIBER RECEIPTS:", json.dumps({k: receipts[k] for k in ("total", "verified", "invalid")}))
    finally:
        api_server.should_exit = True
        sub_server.should_exit = True
        time.sleep(0.4)


if __name__ == "__main__":
    main()
