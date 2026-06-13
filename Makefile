.PHONY: install run ingest ingest-local eval eval-fast eval-full \
        dashboard docker-build docker-run test test-unit test-security \
        lint format migrate demo

# Install all Python dependencies
install:
	pip install -r requirements.txt

# Run FastAPI development server
run:
	uvicorn api.main:app --reload --host 0.0.0.0 --port 8000

# Ingest policy docs and CSVs into Neon + pgvector (requires NEON_DATABASE_URL)
ingest:
	python -m agent.ingest.ingest

# Ingest using local Docker postgres+pgvector (no Neon required)
ingest-local:
	docker compose -f docker/docker-compose-local.yml up -d postgres
	sleep 3
	python -m agent.ingest.ingest

# Run fast eval suite (~10 critical cases, for CI per-PR)
eval:
	python evals/run_eval.py --suite fast

eval-fast:
	python evals/run_eval.py --suite fast

# Run full eval suite (~30 + security cases, for nightly)
eval-full:
	python evals/run_eval.py --suite full

# Launch Streamlit observability dashboard
dashboard:
	streamlit run scripts/dashboard.py

# Build Docker image
docker-build:
	docker build -t ops-copilot -f docker/Dockerfile .

# Run containerised (requires .env file)
docker-run:
	docker run --env-file .env -p 8000:8000 ops-copilot

# Run all tests
test:
	pytest tests/ -v

# Run unit tests only (skip security tests)
test-unit:
	pytest tests/ -v -m "not security"

# Run security-specific tests
test-security:
	pytest tests/test_injection.py tests/test_rbac.py -v

# Lint with ruff
lint:
	ruff check agent/ api/ evals/ scripts/ tests/

# Format with ruff
format:
	ruff format agent/ api/ evals/ scripts/ tests/

# Run Alembic migrations against Neon (requires NEON_DATABASE_URL in .env)
migrate:
	alembic -c migrations/alembic.ini upgrade head

# Run the 5-interaction demo script and save output to logs/
demo:
	python scripts/run_demo.py
