"""Generate crisp hero banner and architecture diagram PNGs via headless Chrome."""

from pathlib import Path
import subprocess
import tempfile

CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "images"

HERO_HTML = """<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    width: 1280px; height: 420px; overflow: hidden;
    background: radial-gradient(circle at 20% 20%, #172d5e 0%, #0a1020 55%, #070b15 100%);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
    color: #f1f5f9;
    display: flex; align-items: center; justify-content: space-between;
    padding: 56px 72px;
    position: relative;
  }
  .grid-bg {
    position: absolute; inset: 0;
    background-image: linear-gradient(rgba(56,189,248,0.06) 1px, transparent 1px),
                      linear-gradient(90deg, rgba(56,189,248,0.06) 1px, transparent 1px);
    background-size: 40px 40px;
    mask-image: radial-gradient(circle at 75% 50%, black 20%, transparent 78%);
  }
  .left { max-width: 720px; position: relative; z-index: 2; }
  .pill {
    display: inline-flex; align-items: center; gap: 8px;
    padding: 6px 14px; border-radius: 999px;
    background: rgba(56,189,248,0.14); border: 1px solid rgba(56,189,248,0.45);
    color: #7dd3fc; font-size: 13px; font-weight: 700; letter-spacing: 0.04em;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    margin-bottom: 22px;
  }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: #22c55e; box-shadow: 0 0 10px #22c55e; }
  h1 {
    font-size: 58px; font-weight: 800; letter-spacing: -0.03em; line-height: 1.05;
    background: linear-gradient(95deg, #ffffff 0%, #bae6fd 55%, #818cf8 100%);
    -webkit-background-clip: text; -webkit-text-fill-color: transparent;
    margin-bottom: 14px;
  }
  h2 { font-size: 22px; font-weight: 500; color: #cbd5e1; margin-bottom: 26px; line-height: 1.35; }
  .chips { display: flex; flex-wrap: wrap; gap: 10px; }
  .chip {
    background: rgba(15,23,42,0.85); border: 1px solid #334155; color: #e2e8f0;
    padding: 7px 14px; border-radius: 8px; font-size: 13px; font-weight: 600;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  .right { position: relative; z-index: 2; width: 390px; }
  .card {
    background: rgba(13, 20, 38, 0.92); border: 1px solid #2b3c63; border-radius: 16px;
    padding: 18px 20px; box-shadow: 0 24px 60px rgba(0,0,0,0.55);
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12.5px;
    display: flex; flex-direction: column; gap: 10px;
  }
  .row {
    display: flex; justify-content: space-between; align-items: center;
    padding: 9px 12px; border-radius: 10px; background: #0a1120; border: 1px solid #1e2c4a;
  }
  .tag-ok { color: #4ade80; font-weight: 700; }
  .tag-sky { color: #38bdf8; font-weight: 700; }
  .tag-amber { color: #fbbf24; font-weight: 700; }
  .tag-red { color: #f87171; font-weight: 700; }
  .card-title { font-size: 11px; color: #94a3b8; letter-spacing: 0.08em; text-transform: uppercase; margin-bottom: 2px; }
</style>
</head>
<body>
  <div class="grid-bg"></div>
  <div class="left">
    <div class="pill"><span class="dot"></span> EVENT-DRIVEN WEBHOOK ENGINE</div>
    <h1>NotifyFlow</h1>
    <h2>Reliable Event Ingestion, HMAC-SHA256 Signed Webhooks, Exponential Backoff Retries &amp; Dead-Letter Queue.</h2>
    <div class="chips">
      <div class="chip">FastAPI</div>
      <div class="chip">SQLAlchemy 2.0</div>
      <div class="chip">HMAC-SHA256</div>
      <div class="chip">Durable Queue</div>
      <div class="chip">DLQ + Replay</div>
      <div class="chip">Docker &amp; CI</div>
    </div>
  </div>
  <div class="right">
    <div class="card">
      <div class="card-title">Live Delivery Pipeline</div>
      <div class="row"><span>POST /events</span><span class="tag-sky">202 ACCEPTED</span></div>
      <div class="row"><span>delivery_jobs</span><span class="tag-amber">3 ENQUEUED</span></div>
      <div class="row"><span>X-Webhook-Signature</span><span class="tag-ok">HMAC v1 ✓</span></div>
      <div class="row"><span>/webhooks/success</span><span class="tag-ok">200 DELIVERED</span></div>
      <div class="row"><span>/webhooks/fail (3/3)</span><span class="tag-red">DEAD_LETTER</span></div>
    </div>
  </div>
</body>
</html>
"""

ARCH_HTML = """<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    width: 1280px; height: 640px; overflow: hidden;
    background: #0a0f1c;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
    color: #f1f5f9;
    padding: 36px 46px;
  }
  .header { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 24px; }
  h1 { font-size: 26px; font-weight: 800; letter-spacing: -0.02em; }
  .sub { font-size: 13px; color: #94a3b8; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
  .canvas {
    position: relative; width: 1188px; height: 500px;
    background: radial-gradient(circle at 50% 45%, #111c36 0%, #0b1120 75%);
    border: 1px solid #243356; border-radius: 18px;
  }
  svg.arrows { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
  .node {
    position: absolute; border-radius: 14px; padding: 14px 16px;
    background: #131d33; border: 1.5px solid #2e4068;
    box-shadow: 0 12px 28px rgba(0,0,0,0.38);
  }
  .node-tag {
    font-size: 10px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    text-transform: uppercase; letter-spacing: 0.08em; margin-bottom: 4px; font-weight: 700;
  }
  .node-title { font-size: 15px; font-weight: 700; color: #f8fafc; margin-bottom: 5px; }
  .node-body { font-size: 11.5px; color: #cbd5e1; line-height: 1.4; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
  .sky { border-color: rgba(56,189,248,0.65); } .sky .node-tag { color: #38bdf8; }
  .indigo { border-color: rgba(129,140,248,0.65); } .indigo .node-tag { color: #a5b4fc; }
  .green { border-color: rgba(34,197,94,0.65); } .green .node-tag { color: #4ade80; }
  .amber { border-color: rgba(245,158,11,0.65); } .amber .node-tag { color: #fbbf24; }
  .red { border-color: rgba(239,68,68,0.65); } .red .node-tag { color: #f87171; }
  .legend {
    position: absolute; bottom: 16px; left: 26px; right: 26px;
    display: flex; justify-content: space-between;
    font-size: 11.5px; color: #94a3b8; font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    border-top: 1px solid #1e2d4d; padding-top: 10px;
  }
</style>
</head>
<body>
  <div class="header">
    <h1>NotifyFlow — Event-Driven Architecture &amp; Delivery Lifecycle</h1>
    <div class="sub">Transactional Ingestion • Durable Queue • HMAC-SHA256 • Exponential Backoff • DLQ</div>
  </div>
  <div class="canvas">
    <svg class="arrows" viewBox="0 0 1188 500">
      <defs>
        <marker id="arrSky" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M 0 0 L 10 5 L 0 10 z" fill="#38bdf8"/>
        </marker>
        <marker id="arrGreen" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M 0 0 L 10 5 L 0 10 z" fill="#22c55e"/>
        </marker>
        <marker id="arrAmber" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M 0 0 L 10 5 L 0 10 z" fill="#f59e0b"/>
        </marker>
        <marker id="arrRed" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M 0 0 L 10 5 L 0 10 z" fill="#ef4444"/>
        </marker>
      </defs>
      <!-- Producer -> Ingestion API -->
      <line x1="205" y1="120" x2="256" y2="120" stroke="#38bdf8" stroke-width="2.4" marker-end="url(#arrSky)"/>
      <!-- Ingestion API -> DB Queue -->
      <line x1="486" y1="120" x2="540" y2="120" stroke="#38bdf8" stroke-width="2.4" marker-end="url(#arrSky)"/>
      <!-- DB Queue -> Delivery Worker -->
      <line x1="665" y1="205" x2="665" y2="258" stroke="#38bdf8" stroke-width="2.4" marker-end="url(#arrSky)"/>
      <!-- Delivery Worker -> Success Subscriber -->
      <path d="M 790 295 L 860 295 L 860 112 L 906 112" fill="none" stroke="#22c55e" stroke-width="2.4" marker-end="url(#arrGreen)"/>
      <!-- Delivery Worker -> Flaky Subscriber -->
      <line x1="790" y1="325" x2="906" y2="262" stroke="#f59e0b" stroke-width="2.4" marker-end="url(#arrAmber)"/>
      <!-- Delivery Worker -> Fail Subscriber -->
      <path d="M 790 355 L 906 392" fill="none" stroke="#ef4444" stroke-width="2.4" marker-end="url(#arrRed)"/>
      <!-- Backoff Loop (Worker -> DB Queue) -->
      <path d="M 540 325 L 430 325 L 430 205 L 540 165" fill="none" stroke="#f59e0b" stroke-width="2" stroke-dasharray="6,5" marker-end="url(#arrAmber)"/>
      <text x="242" y="280" fill="#fbbf24" font-size="11" font-family="ui-monospace, monospace">Retry: 2^n backoff + jitter</text>
      <!-- Worker -> DLQ -->
      <path d="M 540 375 L 330 375" fill="none" stroke="#ef4444" stroke-width="2.4" marker-end="url(#arrRed)"/>
      <text x="372" y="365" fill="#fca5a5" font-size="11" font-family="ui-monospace, monospace">attempts == max</text>
      <!-- DLQ Replay -> DB Queue -->
      <path d="M 190 315 L 190 235 L 540 148" fill="none" stroke="#a5b4fc" stroke-width="1.8" stroke-dasharray="5,5" marker-end="url(#arrSky)"/>
      <text x="200" y="246" fill="#a5b4fc" font-size="10.5" font-family="ui-monospace, monospace">POST /dlq/{id}/replay</text>
      <!-- Arrow labels -->
      <text x="208" y="108" fill="#7dd3fc" font-size="10.5" font-family="ui-monospace, monospace">POST</text>
      <text x="492" y="108" fill="#7dd3fc" font-size="10.5" font-family="ui-monospace, monospace">atomic</text>
      <text x="676" y="236" fill="#7dd3fc" font-size="10.5" font-family="ui-monospace, monospace">SKIP LOCKED</text>
      <text x="802" y="102" fill="#4ade80" font-size="10.5" font-family="ui-monospace, monospace">200 OK</text>
    </svg>

    <div class="node sky" style="left:28px; top:66px; width:175px;">
      <div class="node-tag">Producer</div>
      <div class="node-title">Client / Postman</div>
      <div class="node-body">POST /events<br/>Idempotency-Key<br/>JSON payload</div>
    </div>

    <div class="node sky" style="left:258px; top:56px; width:228px;">
      <div class="node-tag">FastAPI :8000</div>
      <div class="node-title">Event Ingestion API</div>
      <div class="node-body">• Validate &amp; deduplicate<br/>• Match wildcard patterns<br/>• Return 202 Accepted</div>
    </div>

    <div class="node indigo" style="left:542px; top:48px; width:248px; height:156px;">
      <div class="node-tag">SQLite / PostgreSQL</div>
      <div class="node-title">Durable Store &amp; Queue</div>
      <div class="node-body">• events (immutable log)<br/>• subscriptions (patterns)<br/>• delivery_jobs (PENDING)<br/>• delivery_attempts (audit)<br/>WAL + atomic job claims</div>
    </div>

    <div class="node indigo" style="left:542px; top:260px; width:248px; height:142px;">
      <div class="node-tag">Async Worker</div>
      <div class="node-title">Webhook Delivery Engine</div>
      <div class="node-body">• Sign HMAC-SHA256 v1<br/>• Set X-Webhook-* headers<br/>• Log latency &amp; HTTP status<br/>• Schedule backoff / DLQ</div>
    </div>

    <div class="node red" style="left:28px; top:318px; width:300px;">
      <div class="node-tag">Dead-Letter Queue</div>
      <div class="node-title">DLQ &amp; Audit Log</div>
      <div class="node-body">status = DEAD_LETTER<br/>Retains all attempt errors,<br/>signatures &amp; manual replay</div>
    </div>

    <div class="node green" style="left:908px; top:56px; width:252px;">
      <div class="node-tag">Subscriber :8001</div>
      <div class="node-title">/webhooks/success</div>
      <div class="node-body">Verifies HMAC-SHA256<br/>±300s replay tolerance<br/>Returns 200 OK</div>
    </div>

    <div class="node amber" style="left:908px; top:200px; width:252px;">
      <div class="node-tag">Subscriber :8001</div>
      <div class="node-title">/webhooks/flaky</div>
      <div class="node-body">Attempt #1 → 503 Retry<br/>Attempt #2 → 200 OK<br/>Demonstrates recovery</div>
    </div>

    <div class="node red" style="left:908px; top:338px; width:252px;">
      <div class="node-tag">Subscriber :8001</div>
      <div class="node-title">/webhooks/fail</div>
      <div class="node-body">3× HTTP 500 errors<br/>Exhausts max_attempts<br/>Moves job → DEAD_LETTER</div>
    </div>

    <div class="legend">
      <span>🔐 Signature: X-Webhook-Signature: t=&lt;unix_ts&gt;,v1=&lt;hmac_sha256&gt;</span>
      <span>⚡ Zero-dependency local mode (SQLite WAL) • Production mode (Postgres + Redis)</span>
    </div>
  </div>
</body>
</html>
"""


def render_html_to_png(html: str, out_path: Path, width: int, height: int) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tmp:
        tmp.write(html)
        tmp_path = Path(tmp.name)
    try:
        subprocess.run(
            [
                CHROME_BIN,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--force-device-scale-factor=2",
                f"--window-size={width},{height}",
                f"--screenshot={out_path}",
                tmp_path.as_uri(),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        tmp_path.unlink(missing_ok=True)


def main() -> None:
    render_html_to_png(HERO_HTML, OUT_DIR / "hero-banner.png", 1280, 420)
    render_html_to_png(ARCH_HTML, OUT_DIR / "architecture-diagram.png", 1280, 640)
    print(f"Generated diagrams in {OUT_DIR}")


if __name__ == "__main__":
    main()
