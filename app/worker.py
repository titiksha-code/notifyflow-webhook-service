"""Async webhook delivery worker with HMAC-SHA256 signing, retries & DLQ."""

import asyncio
import logging
import socket
import time
import uuid

import httpx
from sqlalchemy.orm import Session, joinedload

from app.config import Settings, get_settings
from app.database import get_session_factory, init_db
from app.models import DeliveryAttempt, DeliveryJob, JobStatus, utcnow
from app.queue import claim_due_jobs, schedule_next_retry
from app.security import canonicalize_payload, sign_payload

logger = logging.getLogger("notifyflow.worker")


def build_webhook_envelope(job: DeliveryJob) -> dict:
    """Build the standardized JSON webhook envelope delivered to subscribers."""
    event = job.event
    return {
        "id": event.id,
        "type": event.event_type,
        "source": event.source,
        "occurred_at": event.occurred_at.isoformat(),
        "ingested_at": event.ingested_at.isoformat(),
        "delivery_id": job.id,
        "attempt": job.attempt_count + 1,
        "data": event.payload,
        "metadata": event.event_metadata or {},
    }


async def deliver_single_job(
    job_id: str,
    http_client: httpx.AsyncClient,
    settings: Settings,
) -> DeliveryJob | None:
    """Execute one delivery attempt for a claimed job and persist the outcome."""
    session_factory = get_session_factory()
    db: Session = session_factory()
    try:
        job = (
            db.query(DeliveryJob)
            .options(joinedload(DeliveryJob.event), joinedload(DeliveryJob.subscription))
            .filter(DeliveryJob.id == job_id)
            .first()
        )
        if not job:
            return None

        sub = job.subscription
        event = job.event
        attempt_number = job.attempt_count + 1
        envelope = build_webhook_envelope(job)
        raw_body = canonicalize_payload(envelope)
        signature_header, timestamp, _ = sign_payload(
            raw_body=raw_body,
            secret=sub.secret,
            scheme=settings.signature_scheme,
        )

        headers = {
            "Content-Type": "application/json",
            "User-Agent": "NotifyFlow-Webhook/1.0",
            "X-Webhook-Id": job.id,
            "X-Webhook-Event": event.event_type,
            "X-Webhook-Event-Id": event.id,
            "X-Webhook-Attempt": str(attempt_number),
            "X-Webhook-Timestamp": str(timestamp),
            "X-Webhook-Signature": signature_header,
        }
        if sub.custom_headers:
            for k, v in sub.custom_headers.items():
                headers[str(k)] = str(v)

        started = time.perf_counter()
        response_status: int | None = None
        response_body: str | None = None
        error_message: str | None = None
        success = False

        try:
            resp = await http_client.post(
                sub.url,
                content=raw_body,
                headers=headers,
                timeout=settings.worker_http_timeout_seconds,
            )
            response_status = resp.status_code
            response_body = resp.text[:1000] if resp.text else ""
            if 200 <= resp.status_code < 300:
                success = True
            else:
                error_message = f"HTTP {resp.status_code}: {response_body[:240]}"
        except httpx.TimeoutException as exc:
            error_message = f"Request timeout after {settings.worker_http_timeout_seconds}s: {exc}"
        except httpx.HTTPError as exc:
            error_message = f"HTTP transport error: {exc}"
        except Exception as exc:  # pragma: no cover - defensive guard
            error_message = f"Unexpected delivery error: {exc}"

        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        now = utcnow()
        next_retry_at = None

        job.attempt_count = attempt_number
        job.last_http_status = response_status
        job.locked_by = None
        job.locked_at = None
        job.updated_at = now

        if success:
            job.status = JobStatus.DELIVERED
            job.delivered_at = now
            job.last_error = None
            logger.info(
                "Delivered job=%s event=%s sub=%s attempt=%d status=%s latency=%dms",
                job.id,
                event.event_type,
                sub.name,
                attempt_number,
                response_status,
                latency_ms,
            )
        elif attempt_number >= job.max_attempts:
            job.status = JobStatus.DEAD_LETTER
            job.dead_lettered_at = now
            job.last_error = error_message
            logger.warning(
                "Dead-lettered job=%s event=%s sub=%s after %d attempts: %s",
                job.id,
                event.event_type,
                sub.name,
                attempt_number,
                error_message,
            )
        else:
            next_retry_at = schedule_next_retry(
                base_seconds=settings.worker_base_backoff_seconds,
                max_seconds=settings.worker_max_backoff_seconds,
                attempt_number=attempt_number,
                jitter=settings.worker_backoff_jitter,
                now=now,
            )
            job.status = JobStatus.RETRYING
            job.next_attempt_at = next_retry_at
            job.last_error = error_message
            logger.info(
                "Scheduled retry job=%s attempt=%d/%d next_at=%s error=%s",
                job.id,
                attempt_number,
                job.max_attempts,
                next_retry_at.isoformat(),
                error_message,
            )

        attempt = DeliveryAttempt(
            job_id=job.id,
            attempt_number=attempt_number,
            target_url=sub.url,
            request_signature=signature_header,
            request_timestamp=timestamp,
            response_status=response_status,
            response_body=response_body,
            latency_ms=latency_ms,
            success=success,
            error_message=error_message,
            next_retry_at=next_retry_at,
            attempted_at=now,
        )
        db.add(attempt)
        db.commit()
        db.refresh(job)
        return job
    finally:
        db.close()


class DeliveryWorker:
    """Background polling worker that drains due webhook delivery jobs."""

    def __init__(self, settings: Settings | None = None, worker_id: str | None = None):
        self.settings = settings or get_settings()
        self.worker_id = worker_id or f"{socket.gethostname()}-{uuid.uuid4().hex[:6]}"
        self._stop_event = asyncio.Event()

    async def process_once(self, http_client: httpx.AsyncClient | None = None) -> int:
        session_factory = get_session_factory()
        db = session_factory()
        try:
            job_ids = claim_due_jobs(
                db=db,
                worker_id=self.worker_id,
                batch_size=self.settings.worker_batch_size,
            )
        finally:
            db.close()

        if not job_ids:
            return 0

        if http_client is not None:
            await asyncio.gather(*(deliver_single_job(jid, http_client, self.settings) for jid in job_ids))
        else:
            async with httpx.AsyncClient() as client:
                await asyncio.gather(*(deliver_single_job(jid, client, self.settings) for jid in job_ids))
        return len(job_ids)

    async def run_forever(self) -> None:
        logger.info("Starting NotifyFlow worker id=%s poll=%.2fs", self.worker_id, self.settings.worker_poll_interval_seconds)
        async with httpx.AsyncClient() as client:
            while not self._stop_event.is_set():
                try:
                    processed = await self.process_once(http_client=client)
                    if processed == 0:
                        await asyncio.wait_for(
                            self._stop_event.wait(),
                            timeout=self.settings.worker_poll_interval_seconds,
                        )
                except asyncio.TimeoutError:
                    continue
                except Exception as exc:  # pragma: no cover - defensive loop guard
                    logger.exception("Worker loop error: %s", exc)
                    await asyncio.sleep(self.settings.worker_poll_interval_seconds)
        logger.info("Stopped NotifyFlow worker id=%s", self.worker_id)

    def stop(self) -> None:
        self._stop_event.set()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    init_db()
    worker = DeliveryWorker()
    try:
        asyncio.run(worker.run_forever())
    except KeyboardInterrupt:
        worker.stop()


if __name__ == "__main__":
    main()
