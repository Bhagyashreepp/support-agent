# Deployment: Vercel + Render

The repository includes a root `render.yaml`; that is the canonical Render Blueprint path. The checked-in services are deployment scaffolding, not proof of a live deployment.

## 1. Database

Use PostgreSQL 16 with the `vector` extension. Render’s selected database plan must permit pgvector. If its lifecycle or extension support is unsuitable, create a Neon pgvector database and set the API’s `DATABASE_URL` to its pooled PostgreSQL URL; the application normalizes `postgresql://` to the async driver form.

Free database plans may expire, suspend, or be deleted after inactivity. Treat the demo as disposable, keep policy sources in Git, and re-run migrations/ingestion after recreation. Do not rely on the current in-memory session adapter for durable or multi-instance conversations.

Run:

```bash
cd backend
alembic upgrade head
python -m app.rag.ingest
```

## 2. Render API

Create a Blueprint from the repository root so Render discovers `/render.yaml`. Configure:

- `DATABASE_URL` — Render or Neon PostgreSQL connection string.
- `SESSION_SECRET` — generated, at least 32 random characters; changing it expires sessions.
- `CORS_ORIGINS_RAW` — exact Vercel production and preview origins, comma-separated.
- `MOCK_LLM=true` for the keyless deterministic demo, or `false` with `OPENAI_API_KEY`.
- `ADMIN_TOKEN` — random secret used only for authenticated policy ingestion.
- `DEMO_CHAOS_ENABLED=false` in public production unless reviewer access is intentionally enabled.

Health endpoints are `/api/v1/health/live` and `/api/v1/health/ready`. The latter requires database, pgvector, and provider configuration.

Render free services cold-start after inactivity. The first API/voice request can therefore take tens of seconds; keep the user-visible reconnect/slow-response state and warm the readiness endpoint immediately before a recorded demo. Free WebSocket and request-duration limits can change, so confirm the current plan before launch.

## 3. Vercel frontend

Import the repository, set the root directory to `frontend`, and configure:

- `NEXT_PUBLIC_API_URL=https://<render-api-host>`
- `NEXT_PUBLIC_WS_URL=wss://<render-api-host>`

These variables are public browser configuration—never put provider, database, admin, or session secrets in `NEXT_PUBLIC_*`. Hosted microphone access requires HTTPS, and voice must use WSS.

## 4. Release order

1. Provision PostgreSQL/pgvector.
2. Deploy the Render API and run Alembic migrations.
3. Run authenticated ingestion or the one-off ingestion command.
4. Deploy Vercel with the Render HTTPS/WSS endpoints.
5. Add the exact Vercel origins to `CORS_ORIGINS_RAW` and redeploy the API.
6. Keep one API instance until the SQL session/event repository and cross-instance fan-out are implemented.

## 5. Smoke test

```bash
curl -fsS https://<render-api-host>/api/v1/health/live
curl -fsS https://<render-api-host>/api/v1/health/ready
curl -fsS https://<render-api-host>/api/v1/demo-accounts
```

Then create a browser session, complete the refund confirmation flow, refresh to verify event replay, run one voice simulation, inspect a trace, and verify that `/api/v1/chaos` returns 404 when chaos is disabled.

## Rollback and recovery

- Roll back API/frontend deploys independently from their provider dashboards.
- Alembic migrations must be reviewed before downgrade; do not destroy a production database to roll back code.
- If the free database expired, provision a replacement, set `DATABASE_URL`, migrate, and re-ingest the corpus.
- If `SESSION_SECRET` was lost or rotated, existing demo sessions are intentionally invalid; create new sessions.
