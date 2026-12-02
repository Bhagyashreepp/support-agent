PYTHON := backend/.venv/bin/python

.PHONY: setup dev stop backend frontend test lint typecheck check db-up migrate ingest eval

setup:
	python3.11 -m venv backend/.venv
	$(PYTHON) -m pip install -e 'backend[dev]'
	cd frontend && npm ci

db-up:
	docker compose up -d --wait db

migrate:
	cd backend && .venv/bin/alembic upgrade head

dev:
	docker compose --profile app up --build

stop:
	docker compose --profile app down

backend:
	@if [ -f .env ]; then . ./.env; fi; \
	export CORS_ORIGINS_RAW="$${CORS_ORIGINS_RAW:-http://localhost:$${FRONTEND_PORT:-3000}}"; \
	cd backend && .venv/bin/uvicorn app.main:app --reload --port "$${API_PORT:-8000}"

frontend:
	@if [ -f .env ]; then . ./.env; fi; \
	export NEXT_PUBLIC_API_URL="$${NEXT_PUBLIC_API_URL:-http://localhost:$${API_PORT:-8000}}"; \
	export NEXT_PUBLIC_WS_URL="$${NEXT_PUBLIC_WS_URL:-ws://localhost:$${API_PORT:-8000}}"; \
	cd frontend && npm run dev -- --port "$${FRONTEND_PORT:-3000}"

test:
	cd backend && .venv/bin/pytest
	cd frontend && npm test -- --run

lint:
	cd backend && .venv/bin/ruff check .
	cd frontend && npm run lint && npm run format:check

typecheck:
	cd frontend && npm run typecheck

check: lint typecheck test
	cd frontend && npm run build

ingest:
	cd backend && .venv/bin/python -m app.rag.ingest

eval:
	cd backend && .venv/bin/python -m app.evals.run
