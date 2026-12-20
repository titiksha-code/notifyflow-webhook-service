"""Pytest fixtures for NotifyFlow."""

from collections.abc import Generator
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.database import configure_database, init_db
from app.main import create_app

TEST_API_KEY = "nf_test_api_key_2026"


@pytest.fixture()
def test_db_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    db_file = tmp_path / "test_notifyflow.db"
    url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("WORKER_ENABLED", "false")
    monkeypatch.setenv("REQUIRE_API_KEY", "true")
    monkeypatch.setenv("INGEST_API_KEY", TEST_API_KEY)
    monkeypatch.setenv("WORKER_BASE_BACKOFF_SECONDS", "0.05")
    monkeypatch.setenv("WORKER_BACKOFF_JITTER", "0.0")
    get_settings.cache_clear()
    configure_database(url)
    init_db()
    return url


@pytest.fixture()
def test_settings(test_db_url: str) -> Settings:
    return get_settings()


@pytest.fixture()
def api_headers() -> dict[str, str]:
    return {"X-API-Key": TEST_API_KEY}


@pytest.fixture()
def client(test_db_url: str) -> Generator[TestClient, None, None]:
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client
