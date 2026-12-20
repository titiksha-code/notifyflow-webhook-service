# Contributing to NotifyFlow

Thank you for contributing! Here's how to set up, test, and submit changes.

## Local Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Running Locally

Start the mock subscriber (port `8001`):
```bash
uvicorn mock_subscriber.app:app --port 8001 --reload
```

Start the NotifyFlow API & background worker (port `8000`):
```bash
uvicorn app.main:app --port 8000 --reload
```

Seed demo subscriptions and events:
```bash
python3 scripts/seed_demo.py
```

## Running Tests

```bash
pytest --cov=app --cov=mock_subscriber --cov-report=term-missing
```

## Pull Request Checklist

- [ ] New behavior is covered by unit or integration tests in `tests/`.
- [ ] All existing tests pass (`pytest`).
- [ ] `python3 -m compileall -q app mock_subscriber scripts tests` succeeds.
- [ ] API changes are reflected in `postman/NotifyFlow.postman_collection.json` and `README.md`.
- [ ] If UI changes affect the README screenshots, regenerate via `python3 scripts/capture_screenshots.py`.
