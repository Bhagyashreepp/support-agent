# Deployment: Vercel + Render

The canonical Render Blueprint is [`/render.yaml`](../render.yaml). It builds the backend Docker image from the repository root so the image includes the policy corpus and versioned price table, provisions Render PostgreSQL, runs Alembic during container startup, and checks `/api/v1/health/live`. The canonical Vercel project configuration is [`/frontend/vercel.json`](../frontend/vercel.json).

This is a demo deployment. Sessions, replay events, and traces currently use an in-memory runtime adapter, so an API restart clears them. Keep one Render API instance until the SQL repository and cross-instance fan-out are implemented.

## 0. Verify and push to GitHub

1. From the repository root, run `make setup` if dependencies are missing, then `make check`. Run `cd frontend && npm run test:e2e` in a separate terminal with Playwright Chromium installed (`npx playwright install chromium`).
2. Run `MOCK_LLM=true make eval`. Review any failed cases in `backend/evals/reports/mock-baseline.json` even when the aggregate thresholds pass.
3. Run `npm audit --omit=dev` from `frontend/`. Resolve the critical Next.js and high PostCSS advisories reported for the current lockfile before deploying publicly. A major framework upgrade requires checking lint, builds, and browser flows again.
4. Review `git status -sb`, `git diff --check`, and `git diff`. Confirm that `git check-ignore .env` reports `.env` and that `git ls-files '.env*' '*/.env*'` shows only safe example files. Stage the files you intend to publish, review `git diff --cached`, and make a Conventional Commit. Push to your GitHub remote and check the Actions tab for passing CI.

## 1. Create the Render Blueprint

1. Push the repository to a Git host supported by Render.
2. In Render, choose **New > Blueprint**, select the repository, and use the repository-root `render.yaml`.
3. Review the `acme-support-api` web service and `acme-support-db` PostgreSQL database. The API uses a production, non-root Python 3.11 image and listens on Render's `PORT`; Uvicorn supports HTTP/SSE and WebSocket connections.
4. Set `CORS_ORIGINS_RAW` to the exact Vercel production origin if known. If Vercel has yet to assign it, use `https://example.invalid` temporarily and replace it in step 2 below after Vercel assigns the domain. Add exact preview origins only when reviewers need them.
5. Leave `SESSION_SECRET` and `ADMIN_TOKEN` as generated values. Do not copy either into Vercel or source control.
6. Leave `MOCK_LLM=true` for the deterministic keyless demo. To use OpenAI, set it to `false` and add `OPENAI_API_KEY` as a secret.
7. Deploy. The Docker startup command runs `alembic upgrade head` before launching Uvicorn. Render's [pre-deploy command](https://render.com/docs/deploys#pre-deploy-command) requires a paid web service. Check the deploy logs for migration errors and verify readiness below.

The first Alembic migration creates the pgvector extension. The database is private to Render (`ipAllowList: []`). If the selected Render plan no longer offers pgvector or its lifecycle is unsuitable, use Neon as described below.

## 2. Deploy `frontend/` to Vercel

1. Import the same repository into Vercel.
2. Set **Root Directory** to `frontend`. Vercel reads `frontend/vercel.json` and runs `npm ci` followed by the Next.js production build.
3. Configure `NEXT_PUBLIC_API_URL=https://<render-service>.onrender.com`.
4. Configure `NEXT_PUBLIC_WS_URL=wss://<render-service>.onrender.com`.
5. Deploy, then copy the final production origin into Render's `CORS_ORIGINS_RAW` and redeploy the API if it changed.

`NEXT_PUBLIC_*` values are shipped to every browser. Only service locations belong there—never provider keys, database URLs, session secrets, or admin tokens. Hosted microphone access requires HTTPS and the voice transport must use WSS.

## 3. Production environment variables

| Variable | Service | Required / production value | Secret | Purpose |
| --- | --- | --- | --- | --- |
| `ENVIRONMENT` | Render | `production` | No | Enables fail-closed production validation. |
| `DATABASE_URL` | Render | Blueprint database connection or Neon direct URL | Yes | PostgreSQL/pgvector connection; `postgresql://` is normalized for asyncpg. |
| `SESSION_SECRET` | Render | Generated value, 32+ characters | Yes | Signs session tokens; rotation invalidates existing sessions. |
| `ADMIN_TOKEN` | Render | Generated value, 32+ characters | Yes | Protects ingestion; send only as `X-Admin-Token`. |
| `CORS_ORIGINS_RAW` | Render | Exact comma-separated Vercel origins | No | Browser origin allowlist; `*` is rejected in production. |
| `MOCK_LLM` | Render | `true` for demo; `false` for OpenAI | No | Keeps the keyless deployment deterministic when enabled. |
| `OPENAI_API_KEY` | Render | Required only when `MOCK_LLM=false` | Yes | Server-side provider credential. |
| `DEMO_CHAOS_ENABLED` | Render | `false` | No | Chaos returns 404 when disabled; production rejects enabling it. |
| `RATE_LIMIT_PER_IP` | Render | `120` (tune after observing traffic) | No | HTTP requests per source IP per 60 seconds. |
| `RATE_LIMIT_PER_SESSION` | Render | `60` | No | Authenticated session requests per 60 seconds. Voice has a separate quota. |
| `DB_POOL_SIZE` | Render | `5` for a small instance | No | Async database pool size. |
| `LOG_LEVEL` | Render | `INFO` | No | Structured server log level; raw sensitive bodies are not logged. |
| `NEXT_PUBLIC_API_URL` | Vercel | Render HTTPS origin | Public | Browser HTTP/SSE base URL. |
| `NEXT_PUBLIC_WS_URL` | Vercel | Render WSS origin | Public | Browser voice WebSocket base URL. |

The remaining tuning variables are documented in `.env.example`. Enter Render secrets in its dashboard or generate them from the Blueprint; enter Vercel variables in Project Settings. Do not use committed `.env` files in either service.

## 4. Post-deploy ingestion

The Docker build includes the mock retrieval index. To populate the PostgreSQL copy after provisioning a database or deploying a corpus update, invoke the protected route from a trusted terminal with `ADMIN_TOKEN` set locally:

```bash
curl --fail-with-body --request POST \
  --header "X-Admin-Token: $ADMIN_TOKEN" \
  https://<render-service>.onrender.com/api/v1/admin/policies/ingest
```

Ingestion is checksum-idempotent. The admin route uses constant-time token comparison, is covered by the global IP rate limit, and returns 401 without the secret. Rotate `ADMIN_TOKEN` if it is exposed.

## 5. Smoke test

```bash
curl -fsS https://<render-service>.onrender.com/api/v1/health/live
curl -fsS https://<render-service>.onrender.com/api/v1/health/ready
curl -fsS https://<render-service>.onrender.com/api/v1/demo-accounts
curl -i --request POST \
  --header "Content-Type: application/json" \
  --data '{"session_id":"00000000-0000-4000-8000-000000000000","mode":"reset_all"}' \
  https://<render-service>.onrender.com/api/v1/chaos
curl -i --request POST https://<render-service>.onrender.com/api/v1/admin/policies/ingest
```

The first two calls should report healthy/ready. The unauthenticated chaos call should be 404 and ingestion should be 401. In the browser, create a session, complete the refund confirmation flow, reconnect SSE, run a voice turn, and inspect the redacted trace drawer.

## Free-tier caveats

- Free Render web services spin down after 15 minutes of inactivity. The first HTTP or WebSocket connection may take tens of seconds and can time out while the service wakes. Open `/api/v1/health/ready` before a recorded demo and let the UI's reconnect state remain visible. See [Render's free hosting limits](https://render.com/docs/free).
- Provider plan names, limits, and availability can change. Confirm current Render terms before launch; the checked-in `plan: free` is not a guarantee of availability.
- Free Render PostgreSQL databases expire after 30 days. Keep policy sources in Git and treat demo data as disposable.
- A service restart clears the current in-memory conversation/session adapter even if PostgreSQL remains available. This limitation is why the Blueprint stays at one instance.

## Swap Render PostgreSQL for Neon

1. Create a Neon project and database in a region near the Render service.
2. In Neon's SQL editor run `CREATE EXTENSION IF NOT EXISTS vector;` (the migration also attempts this).
3. Select the direct connection string for this single API instance and keep TLS enabled. For the SQLAlchemy asyncpg driver, use `?ssl=verify-full` in place of the libpq-style `sslmode` and `channel_binding` parameters.
4. In the Render API environment, replace `DATABASE_URL` with that Neon URL. Remove the `fromDatabase` binding in a private Blueprint fork if later Blueprint syncs would overwrite it.
5. Redeploy; the application converts the `postgresql://` prefix for asyncpg.
6. Confirm startup applied the migrations, then run the protected ingestion request above.
7. Confirm `/api/v1/health/ready` reports `database` and `vector_extension` as `true` before deleting the Render database.

Neon can also suspend compute on free plans, so the first database-backed readiness or ingestion request may be slower.

## Rollback and recovery

- Roll back API and frontend deploys independently in their provider dashboards.
- Review Alembic changes before any downgrade; do not destroy a database to roll back application code.
- If the database expired, provision a replacement, update `DATABASE_URL`, migrate, and re-ingest.
- If `SESSION_SECRET` is lost or rotated, existing sessions are intentionally invalid. Create new sessions.
- If `ADMIN_TOKEN` is rotated, update only the operator workflow; the browser never needs it.
