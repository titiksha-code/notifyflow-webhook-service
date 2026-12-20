from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    app_name: str = "NotifyFlow"
    app_env: str = "development"
    database_url: str = "sqlite:///./data/notifyflow.db"

    # Worker & retry policy
    worker_enabled: bool = True
    worker_poll_interval_seconds: float = 0.5
    worker_batch_size: int = 10
    worker_max_attempts: int = 3
    worker_base_backoff_seconds: float = 1.0
    worker_max_backoff_seconds: float = 60.0
    worker_http_timeout_seconds: float = 5.0
    worker_backoff_jitter: float = 0.15

    # Event ingestion authentication
    require_api_key: bool = True
    ingest_api_key: str = "nf_dev_api_key_2026"

    # Webhook signature policy
    signature_tolerance_seconds: int = 300
    signature_scheme: str = "v1"

    # Mock subscriber defaults (demo helpers)
    mock_subscriber_url: str = "http://127.0.0.1:8001"
    mock_subscriber_secret: str = "whsec_notifyflow_demo_secret_2026"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.database_url.startswith("sqlite:///"):
        db_path = settings.database_url.removeprefix("sqlite:///")
        if db_path and db_path != ":memory:":
            Path(db_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    return settings
