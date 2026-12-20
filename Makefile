.PHONY: install run-api run-subscriber demo test screenshots lint

install:
	pip install -r requirements.txt

run-api:
	uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

run-subscriber:
	uvicorn mock_subscriber.app:app --host 127.0.0.1 --port 8001 --reload

demo:
	python3 scripts/seed_demo.py

test:
	pytest --cov=app --cov=mock_subscriber --cov-report=term-missing

screenshots:
	python3 scripts/capture_screenshots.py

diagrams:
	python3 scripts/generate_diagrams.py

lint:
	python3 -m compileall -q app mock_subscriber scripts tests
