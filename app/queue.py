"""Durable queue operations backed by SQLAlchemy (SQLite / PostgreSQL)."""

from datetime import datetime, timedelta, timezone
import random
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import DeliveryJob, Event, JobStatus, Subscription, utcnow
from app.matching import subscription_matches_event


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_backoff_delay(
    attempt_number: int,
    base_seconds: float = 1.0,
    max_seconds: float = 60.0,
    jitter: float = 0.15,
) -> float:
    """Calculate exponential backoff delay with optional bounded jitter."""
    exponent = max(0, attempt_number - 1)
    raw = min(max_seconds, base_seconds * (2 ** exponent))
    if jitter <= 0:
        return round(raw, 3)
    factor = 1.0 + random.uniform(-jitter, jitter)
    return round(min(max_seconds, max(0.05, raw * factor)), 3)


def enqueue_jobs_for_event(db: Session, event: Event) -> list[DeliveryJob]:
    """Match active subscriptions and enqueue durable delivery jobs atomically."""
    subscriptions = db.scalars(
        select(Subscription).where(Subscription.is_active.is_(True))
    ).all()

    now = utcnow()
    created_jobs: list[DeliveryJob] = []
    for sub in subscriptions:
        if subscription_matches_event(event.event_type, sub.event_types):
            job = DeliveryJob(
                event_id=event.id,
                subscription_id=sub.id,
                status=JobStatus.PENDING,
                attempt_count=0,
                max_attempts=sub.max_attempts,
                next_attempt_at=now,
            )
            db.add(job)
            created_jobs.append(job)

    db.flush()
    return created_jobs


def claim_due_jobs(
    db: Session,
    worker_id: str,
    batch_size: int = 10,
) -> list[str]:
    """Atomically claim due PENDING or RETRYING jobs and return their IDs.

    Uses ``SELECT ... FOR UPDATE SKIP LOCKED`` on PostgreSQL and optimistic
    compare-and-swap updates on SQLite so concurrent workers never double-claim.
    """
    now = utcnow()
    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"

    query = (
        select(DeliveryJob.id)
        .where(
            DeliveryJob.status.in_([JobStatus.PENDING, JobStatus.RETRYING]),
            DeliveryJob.next_attempt_at <= now,
        )
        .order_by(DeliveryJob.next_attempt_at.asc(), DeliveryJob.created_at.asc())
        .limit(batch_size)
    )

    if dialect == "postgresql":
        query = query.with_for_update(skip_locked=True)

    candidate_ids = list(db.scalars(query).all())
    if not candidate_ids:
        return []

    claimed_ids: list[str] = []
    for job_id in candidate_ids:
        stmt = (
            update(DeliveryJob)
            .where(
                DeliveryJob.id == job_id,
                DeliveryJob.status.in_([JobStatus.PENDING, JobStatus.RETRYING]),
            )
            .values(
                status=JobStatus.IN_PROGRESS,
                locked_by=worker_id,
                locked_at=now,
                updated_at=now,
            )
        )
        result = db.execute(stmt)
        if result.rowcount == 1:
            claimed_ids.append(job_id)

    db.commit()
    return claimed_ids


def schedule_next_retry(
    base_seconds: float,
    max_seconds: float,
    attempt_number: int,
    jitter: float = 0.15,
    now: datetime | None = None,
) -> datetime:
    current = _ensure_utc(now or utcnow())
    delay = compute_backoff_delay(
        attempt_number=attempt_number,
        base_seconds=base_seconds,
        max_seconds=max_seconds,
        jitter=jitter,
    )
    return current + timedelta(seconds=delay)
