from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from app.models import JobStatus


class SubscriptionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120, examples=["Orders Mock Subscriber"])
    url: HttpUrl = Field(..., examples=["http://127.0.0.1:8001/webhooks/success"])
    event_types: list[str] = Field(..., min_length=1, examples=[["order.created", "payment.*"]])
    secret: str | None = Field(default=None, min_length=8, max_length=128)
    custom_headers: dict[str, str] = Field(default_factory=dict)
    is_active: bool = True
    max_attempts: int = Field(default=3, ge=1, le=10)

    @field_validator("event_types")
    @classmethod
    def normalize_event_types(cls, values: list[str]) -> list[str]:
        cleaned = [v.strip() for v in values if v.strip()]
        if not cleaned:
            raise ValueError("At least one non-empty event type pattern is required.")
        return list(dict.fromkeys(cleaned))


class SubscriptionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    url: HttpUrl | None = None
    event_types: list[str] | None = None
    custom_headers: dict[str, str] | None = None
    is_active: bool | None = None
    max_attempts: int | None = Field(default=None, ge=1, le=10)


class SubscriptionResponse(BaseModel):
    id: str
    name: str
    url: str
    event_types: list[str]
    secret_preview: str
    custom_headers: dict[str, str]
    is_active: bool
    max_attempts: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class SubscriptionSecretResponse(BaseModel):
    id: str
    secret: str
    rotated_at: datetime


class EventIngestRequest(BaseModel):
    event_type: str = Field(..., min_length=1, max_length=120, examples=["order.created"])
    source: str = Field(default="api", min_length=1, max_length=120, examples=["checkout-service"])
    idempotency_key: str | None = Field(default=None, max_length=128)
    payload: dict[str, Any] = Field(..., examples=[{"order_id": "ord_90421", "amount": 149.99, "currency": "USD"}])
    metadata: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime | None = None


class EventAcceptedResponse(BaseModel):
    event_id: str
    event_type: str
    status: str = "accepted"
    idempotent_replay: bool = False
    matched_subscriptions: int
    enqueued_jobs: int
    job_ids: list[str]
    ingested_at: datetime


class EventResponse(BaseModel):
    id: str
    event_type: str
    source: str
    idempotency_key: str | None
    payload: dict[str, Any]
    metadata: dict[str, Any]
    occurred_at: datetime
    ingested_at: datetime
    job_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class DeliveryAttemptResponse(BaseModel):
    id: str
    job_id: str
    attempt_number: int
    target_url: str
    request_signature: str
    request_timestamp: int
    response_status: int | None
    response_body: str | None
    latency_ms: int
    success: bool
    error_message: str | None
    next_retry_at: datetime | None
    attempted_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DeliveryJobResponse(BaseModel):
    id: str
    event_id: str
    event_type: str
    subscription_id: str
    subscription_name: str
    target_url: str
    status: JobStatus
    attempt_count: int
    max_attempts: int
    next_attempt_at: datetime
    last_http_status: int | None
    last_error: str | None
    delivered_at: datetime | None
    dead_lettered_at: datetime | None
    created_at: datetime
    updated_at: datetime
    attempts: list[DeliveryAttemptResponse] = Field(default_factory=list)


class MetricsResponse(BaseModel):
    total_events: int
    active_subscriptions: int
    total_subscriptions: int
    jobs_pending: int
    jobs_in_progress: int
    jobs_retrying: int
    jobs_delivered: int
    jobs_dead_letter: int
    total_attempts: int
    delivery_success_rate: float
    avg_latency_ms: float


class ReplayResponse(BaseModel):
    job_id: str
    previous_status: JobStatus
    new_status: JobStatus
    message: str
