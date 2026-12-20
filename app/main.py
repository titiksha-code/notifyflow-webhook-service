"""FastAPI entrypoint for NotifyFlow Event-Driven Notification & Webhook Delivery Service."""

import asyncio
from contextlib import asynccontextmanager, suppress
import hmac
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, joinedload

from app import __version__
from app.config import get_settings
from app.database import get_db, init_db
from app.models import (
    DeliveryAttempt,
    DeliveryJob,
    Event,
    JobStatus,
    Subscription,
    generate_signing_secret,
    utcnow,
)
from app.queue import enqueue_jobs_for_event
from app.schemas import (
    DeliveryAttemptResponse,
    DeliveryJobResponse,
    EventAcceptedResponse,
    EventIngestRequest,
    EventResponse,
    MetricsResponse,
    ReplayResponse,
    SubscriptionCreate,
    SubscriptionResponse,
    SubscriptionSecretResponse,
    SubscriptionUpdate,
)
from app.security import mask_secret
from app.worker import DeliveryWorker

STATIC_DIR = Path(__file__).parent / "static"


def _to_subscription_response(sub: Subscription) -> SubscriptionResponse:
    return SubscriptionResponse(
        id=sub.id,
        name=sub.name,
        url=sub.url,
        event_types=sub.event_types,
        secret_preview=mask_secret(sub.secret),
        custom_headers=sub.custom_headers or {},
        is_active=sub.is_active,
        max_attempts=sub.max_attempts,
        created_at=sub.created_at,
        updated_at=sub.updated_at,
    )


def _to_job_response(job: DeliveryJob, include_attempts: bool = True) -> DeliveryJobResponse:
    attempts = []
    if include_attempts:
        attempts = [DeliveryAttemptResponse.model_validate(a) for a in job.attempts]
    return DeliveryJobResponse(
        id=job.id,
        event_id=job.event_id,
        event_type=job.event.event_type if job.event else "unknown",
        subscription_id=job.subscription_id,
        subscription_name=job.subscription.name if job.subscription else "unknown",
        target_url=job.subscription.url if job.subscription else "",
        status=job.status,
        attempt_count=job.attempt_count,
        max_attempts=job.max_attempts,
        next_attempt_at=job.next_attempt_at,
        last_http_status=job.last_http_status,
        last_error=job.last_error,
        delivered_at=job.delivered_at,
        dead_lettered_at=job.dead_lettered_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
        attempts=attempts,
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    init_db()
    worker: DeliveryWorker | None = None
    worker_task: asyncio.Task[Any] | None = None

    if settings.worker_enabled:
        worker = DeliveryWorker(settings=settings)
        worker_task = asyncio.create_task(worker.run_forever())

    _app.state.worker = worker
    try:
        yield
    finally:
        if worker is not None:
            worker.stop()
        if worker_task is not None:
            with suppress(asyncio.CancelledError):
                await asyncio.wait_for(worker_task, timeout=3.0)


def create_app() -> FastAPI:
    app = FastAPI(
        title="NotifyFlow — Event-Driven Notification & Webhook Delivery Service",
        description=(
            "Production-style event ingestion and webhook delivery engine featuring "
            "HMAC-SHA256 signing, wildcard subscription routing, durable queueing, "
            "exponential backoff retries, and a dead-letter queue with manual replay."
        ),
        version=__version__,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        details = [
            {
                "field": ".".join(str(part) for part in err.get("loc", []) if part != "body"),
                "message": err.get("msg", "Invalid value"),
                "type": err.get("type", "validation_error"),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": "validation_error",
                "message": "Request payload validation failed",
                "details": details,
            },
        )

    def require_ingest_api_key(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> None:
        settings = get_settings()
        if not settings.require_api_key:
            return
        candidate = x_api_key
        if not candidate and authorization and authorization.lower().startswith("bearer "):
            candidate = authorization[7:].strip()
        if not candidate or not hmac.compare_digest(candidate, settings.ingest_api_key):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing or invalid API key. Provide a valid X-API-Key or Bearer token.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    @app.get("/", include_in_schema=False)
    def dashboard() -> Response:
        index_path = STATIC_DIR / "dashboard.html"
        if index_path.exists():
            return FileResponse(index_path)
        return JSONResponse({"service": "NotifyFlow", "status": "ok", "docs": "/docs"})

    @app.get("/health", tags=["System"])
    def health_check(db: Session = Depends(get_db)) -> dict[str, Any]:
        db.execute(select(1))
        settings = get_settings()
        return {
            "status": "healthy",
            "service": settings.app_name,
            "version": __version__,
            "worker_enabled": settings.worker_enabled,
            "timestamp": utcnow().isoformat(),
        }

    @app.get("/metrics", response_model=MetricsResponse, tags=["System"])
    def get_metrics(db: Session = Depends(get_db)) -> MetricsResponse:
        total_events = db.scalar(select(func.count(Event.id))) or 0
        total_subs = db.scalar(select(func.count(Subscription.id))) or 0
        active_subs = (
            db.scalar(select(func.count(Subscription.id)).where(Subscription.is_active.is_(True))) or 0
        )

        status_counts: dict[JobStatus, int] = {s: 0 for s in JobStatus}
        rows = db.execute(
            select(DeliveryJob.status, func.count(DeliveryJob.id)).group_by(DeliveryJob.status)
        ).all()
        for job_status, count in rows:
            status_counts[job_status] = int(count)

        total_attempts = db.scalar(select(func.count(DeliveryAttempt.id))) or 0
        avg_latency = db.scalar(select(func.avg(DeliveryAttempt.latency_ms))) or 0.0
        terminal = status_counts[JobStatus.DELIVERED] + status_counts[JobStatus.DEAD_LETTER]
        success_rate = round((status_counts[JobStatus.DELIVERED] / terminal) * 100.0, 1) if terminal > 0 else 100.0

        return MetricsResponse(
            total_events=int(total_events),
            active_subscriptions=int(active_subs),
            total_subscriptions=int(total_subs),
            jobs_pending=status_counts[JobStatus.PENDING],
            jobs_in_progress=status_counts[JobStatus.IN_PROGRESS],
            jobs_retrying=status_counts[JobStatus.RETRYING],
            jobs_delivered=status_counts[JobStatus.DELIVERED],
            jobs_dead_letter=status_counts[JobStatus.DEAD_LETTER],
            total_attempts=int(total_attempts),
            delivery_success_rate=success_rate,
            avg_latency_ms=round(float(avg_latency), 1),
        )

    # ── Subscriptions ──────────────────────────────────────────────────────────

    @app.post(
        "/subscriptions",
        response_model=SubscriptionResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["Subscriptions"],
    )
    def create_subscription(
        payload: SubscriptionCreate,
        db: Session = Depends(get_db),
    ) -> SubscriptionResponse:
        sub = Subscription(
            name=payload.name,
            url=str(payload.url),
            event_types=payload.event_types,
            secret=payload.secret or generate_signing_secret(),
            custom_headers=payload.custom_headers,
            is_active=payload.is_active,
            max_attempts=payload.max_attempts,
        )
        db.add(sub)
        db.commit()
        db.refresh(sub)
        return _to_subscription_response(sub)

    @app.get("/subscriptions", response_model=list[SubscriptionResponse], tags=["Subscriptions"])
    def list_subscriptions(
        active_only: bool = Query(default=False),
        db: Session = Depends(get_db),
    ) -> list[SubscriptionResponse]:
        query = select(Subscription).order_by(desc(Subscription.created_at))
        if active_only:
            query = query.where(Subscription.is_active.is_(True))
        subs = db.scalars(query).all()
        return [_to_subscription_response(s) for s in subs]

    @app.get("/subscriptions/{subscription_id}", response_model=SubscriptionResponse, tags=["Subscriptions"])
    def get_subscription(subscription_id: str, db: Session = Depends(get_db)) -> SubscriptionResponse:
        sub = db.get(Subscription, subscription_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Subscription not found")
        return _to_subscription_response(sub)

    @app.patch("/subscriptions/{subscription_id}", response_model=SubscriptionResponse, tags=["Subscriptions"])
    def update_subscription(
        subscription_id: str,
        payload: SubscriptionUpdate,
        db: Session = Depends(get_db),
    ) -> SubscriptionResponse:
        sub = db.get(Subscription, subscription_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Subscription not found")
        if payload.name is not None:
            sub.name = payload.name
        if payload.url is not None:
            sub.url = str(payload.url)
        if payload.event_types is not None:
            sub.event_types = payload.event_types
        if payload.custom_headers is not None:
            sub.custom_headers = payload.custom_headers
        if payload.is_active is not None:
            sub.is_active = payload.is_active
        if payload.max_attempts is not None:
            sub.max_attempts = payload.max_attempts
        sub.updated_at = utcnow()
        db.commit()
        db.refresh(sub)
        return _to_subscription_response(sub)

    @app.post(
        "/subscriptions/{subscription_id}/rotate-secret",
        response_model=SubscriptionSecretResponse,
        tags=["Subscriptions"],
    )
    def rotate_subscription_secret(
        subscription_id: str,
        db: Session = Depends(get_db),
    ) -> SubscriptionSecretResponse:
        sub = db.get(Subscription, subscription_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Subscription not found")
        sub.secret = generate_signing_secret()
        sub.updated_at = utcnow()
        db.commit()
        db.refresh(sub)
        return SubscriptionSecretResponse(
            id=sub.id,
            secret=sub.secret,
            rotated_at=sub.updated_at,
        )

    @app.delete("/subscriptions/{subscription_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Subscriptions"])
    def delete_subscription(subscription_id: str, db: Session = Depends(get_db)) -> Response:
        sub = db.get(Subscription, subscription_id)
        if not sub:
            raise HTTPException(status_code=404, detail="Subscription not found")
        db.delete(sub)
        db.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # ── Event Ingestion ────────────────────────────────────────────────────────

    @app.post(
        "/events",
        response_model=EventAcceptedResponse,
        status_code=status.HTTP_202_ACCEPTED,
        tags=["Events"],
        dependencies=[Depends(require_ingest_api_key)],
    )
    def ingest_event(
        payload: EventIngestRequest,
        idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
        db: Session = Depends(get_db),
    ) -> EventAcceptedResponse:
        """Accept an event, persist it atomically, and enqueue matching delivery jobs."""
        idem_key = idempotency_key_header or payload.idempotency_key

        if idem_key:
            existing = db.scalars(
                select(Event)
                .options(joinedload(Event.jobs))
                .where(Event.idempotency_key == idem_key)
            ).first()
            if existing:
                return EventAcceptedResponse(
                    event_id=existing.id,
                    event_type=existing.event_type,
                    status="accepted",
                    idempotent_replay=True,
                    matched_subscriptions=len(existing.jobs),
                    enqueued_jobs=0,
                    job_ids=[j.id for j in existing.jobs],
                    ingested_at=existing.ingested_at,
                )

        event = Event(
            event_type=payload.event_type.strip(),
            source=payload.source.strip(),
            idempotency_key=idem_key,
            payload=payload.payload,
            event_metadata=payload.metadata,
            occurred_at=payload.occurred_at or utcnow(),
            ingested_at=utcnow(),
        )
        db.add(event)
        db.flush()

        jobs = enqueue_jobs_for_event(db, event)
        db.commit()
        db.refresh(event)

        return EventAcceptedResponse(
            event_id=event.id,
            event_type=event.event_type,
            status="accepted",
            idempotent_replay=False,
            matched_subscriptions=len(jobs),
            enqueued_jobs=len(jobs),
            job_ids=[j.id for j in jobs],
            ingested_at=event.ingested_at,
        )

    @app.get("/events", response_model=list[EventResponse], tags=["Events"])
    def list_events(
        event_type: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        db: Session = Depends(get_db),
    ) -> list[EventResponse]:
        query = (
            select(Event)
            .options(joinedload(Event.jobs))
            .order_by(desc(Event.ingested_at))
            .limit(limit)
        )
        if event_type:
            query = query.where(Event.event_type == event_type)
        events = db.scalars(query).unique().all()
        return [
            EventResponse(
                id=e.id,
                event_type=e.event_type,
                source=e.source,
                idempotency_key=e.idempotency_key,
                payload=e.payload,
                metadata=e.event_metadata or {},
                occurred_at=e.occurred_at,
                ingested_at=e.ingested_at,
                job_count=len(e.jobs),
            )
            for e in events
        ]

    @app.get("/events/{event_id}", response_model=EventResponse, tags=["Events"])
    def get_event(event_id: str, db: Session = Depends(get_db)) -> EventResponse:
        event = db.scalars(
            select(Event).options(joinedload(Event.jobs)).where(Event.id == event_id)
        ).first()
        if not event:
            raise HTTPException(status_code=404, detail="Event not found")
        return EventResponse(
            id=event.id,
            event_type=event.event_type,
            source=event.source,
            idempotency_key=event.idempotency_key,
            payload=event.payload,
            metadata=event.event_metadata or {},
            occurred_at=event.occurred_at,
            ingested_at=event.ingested_at,
            job_count=len(event.jobs),
        )

    # ── Queue, Delivery Jobs, Attempts & DLQ ───────────────────────────────────

    @app.get("/jobs", response_model=list[DeliveryJobResponse], tags=["Delivery Queue"])
    def list_jobs(
        job_status: JobStatus | None = Query(default=None, alias="status"),
        event_id: str | None = Query(default=None),
        subscription_id: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=200),
        db: Session = Depends(get_db),
    ) -> list[DeliveryJobResponse]:
        query = (
            select(DeliveryJob)
            .options(
                joinedload(DeliveryJob.event),
                joinedload(DeliveryJob.subscription),
                joinedload(DeliveryJob.attempts),
            )
            .order_by(desc(DeliveryJob.created_at))
            .limit(limit)
        )
        if job_status is not None:
            query = query.where(DeliveryJob.status == job_status)
        if event_id:
            query = query.where(DeliveryJob.event_id == event_id)
        if subscription_id:
            query = query.where(DeliveryJob.subscription_id == subscription_id)

        jobs = db.scalars(query).unique().all()
        return [_to_job_response(j) for j in jobs]

    @app.get("/jobs/{job_id}", response_model=DeliveryJobResponse, tags=["Delivery Queue"])
    def get_job(job_id: str, db: Session = Depends(get_db)) -> DeliveryJobResponse:
        job = db.scalars(
            select(DeliveryJob)
            .options(
                joinedload(DeliveryJob.event),
                joinedload(DeliveryJob.subscription),
                joinedload(DeliveryJob.attempts),
            )
            .where(DeliveryJob.id == job_id)
        ).first()
        if not job:
            raise HTTPException(status_code=404, detail="Delivery job not found")
        return _to_job_response(job)

    @app.get("/attempts", response_model=list[DeliveryAttemptResponse], tags=["Delivery Queue"])
    def list_attempts(
        job_id: str | None = Query(default=None),
        success: bool | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        db: Session = Depends(get_db),
    ) -> list[DeliveryAttemptResponse]:
        query = select(DeliveryAttempt).order_by(desc(DeliveryAttempt.attempted_at)).limit(limit)
        if job_id:
            query = query.where(DeliveryAttempt.job_id == job_id)
        if success is not None:
            query = query.where(DeliveryAttempt.success.is_(success))
        attempts = db.scalars(query).all()
        return [DeliveryAttemptResponse.model_validate(a) for a in attempts]

    @app.get("/dlq", response_model=list[DeliveryJobResponse], tags=["Dead-Letter Queue"])
    def list_dead_letters(
        limit: int = Query(default=100, ge=1, le=200),
        db: Session = Depends(get_db),
    ) -> list[DeliveryJobResponse]:
        jobs = (
            db.scalars(
                select(DeliveryJob)
                .options(
                    joinedload(DeliveryJob.event),
                    joinedload(DeliveryJob.subscription),
                    joinedload(DeliveryJob.attempts),
                )
                .where(DeliveryJob.status == JobStatus.DEAD_LETTER)
                .order_by(desc(DeliveryJob.dead_lettered_at))
                .limit(limit)
            )
            .unique()
            .all()
        )
        return [_to_job_response(j) for j in jobs]

    @app.post("/dlq/{job_id}/replay", response_model=ReplayResponse, tags=["Dead-Letter Queue"])
    def replay_dead_letter(job_id: str, db: Session = Depends(get_db)) -> ReplayResponse:
        job = db.get(DeliveryJob, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Delivery job not found")
        if job.status != JobStatus.DEAD_LETTER:
            raise HTTPException(
                status_code=409,
                detail=f"Only DEAD_LETTER jobs can be replayed (current status: {job.status.value})",
            )

        previous = job.status
        job.status = JobStatus.PENDING
        job.attempt_count = 0
        job.next_attempt_at = utcnow()
        job.dead_lettered_at = None
        job.last_error = None
        job.updated_at = utcnow()
        db.commit()

        return ReplayResponse(
            job_id=job.id,
            previous_status=previous,
            new_status=job.status,
            message="Job reset to PENDING and queued for immediate redelivery.",
        )

    return app


app = create_app()
