# Acme Cloud Support Intelligence

A full-stack, observable customer-support agent for streaming chat and live voice. It grounds answers in tier-specific policy, verifies claims independently, performs a bounded multi-tool workflow, and escalates rather than guessing.

## Run locally

Requirements: Docker Desktop, or Python 3.11 plus Node 20.

```bash
make db-up
make migrate
make dev
```

Open `http://localhost:3000`. Mock mode is enabled by default and needs no API keys. The API is at `http://localhost:8000`; OpenAPI docs are at `/docs`.

For native development:

```bash
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -e '.[dev]'
cd ../frontend && npm install
make backend  # terminal 1
make frontend # terminal 2
```

Run `make check` before handoff.

## Architecture

The Next.js client posts turns to FastAPI and consumes a replayable SSE stream. Voice uses one WebSocket for JSON controls plus binary audio. Both enter the same bounded state machine and share session facts. The state machine retrieves policy, verifies prerequisites, executes typed mock tools, independently checks grounding, and then streams an answer or escalation.

`shared/events/schema.json` is the canonical event envelope. Events have UUID correlation IDs and monotonically increasing per-session sequences. The fixture catalog covers every event type and is validated by both Python and TypeScript contract tests. SSE reconnects using event IDs; consumers deduplicate by `event_id`. Displayed traces contain operational summaries, never chain-of-thought.

Alembic models customers, sessions, facts, messages, policies/chunks, interactions, idempotency keys, tool executions, replayable events, traces, citations, and evaluation records. The Phase 1 conversation runtime still uses an in-memory adapter while the durable repository is wired in Phase 2; restarting the API therefore clears demo sessions. Readiness nevertheless requires PostgreSQL and the `vector` extension.

The readiness response reports database, pgvector, provider, and `MOCK_LLM` state. Configuration is validated at startup; when real providers are enabled, a missing `OPENAI_API_KEY` produces an actionable error. Requests receive `X-Request-ID`, structured logs redact sensitive keys and email addresses, and the local rate-limit scaffold enforces independent per-IP and per-session windows.

## RAG and chunking

Policy ingestion is heading-aware and configured for 400–600-token chunks with 12% overlap. Section path, tier, effective version, and checksum metadata are retained. This is preferable to fixed character windows because policy headings are meaningful authorization boundaries. Retrieval combines metadata filtering and similarity; mock mode uses deterministic local scoring.

Answers require both a confidence threshold and a separate verification pass. Low confidence, conflicting evidence, unsupported claims, legal/security/payment-card topics, and out-of-policy requests escalate. Baseline eval goals are hit-rate@5 ≥ 0.90 and guardrail behavior accuracy ≥ 0.90.

## Agent and tools

The explicit flow is receive → retrieve → verify prerequisites → execute tools → verify grounding → respond/escalate. Account-action requests call identity verification, subscription lookup, contract lookup, tier documentation, and an idempotent simulated service-credit action. Steps are bounded, cancellable, schema-checked, and streamed to the UI.

All business tools are intentionally mock systems. No real account or financial mutation occurs.

## Voice

The browser captures microphone chunks and sends them over WS. Provider-neutral STT produces the turn; TTS returns PCM chunks and synchronized control events. Interruption cancels the active generation/playback generation. Automated mock STT/TTS is deterministic. Raw audio is not persisted. Browser codec behavior varies; text chat remains available as a fallback.

## Resilience and failure injection

Set `FAILURE_MODE` to `llm_timeout`, `llm_rate_limit`, `verification_fail`, or `tool_<tool_name>` (for example, `tool_get_contract`). Failures emit safe typed errors and a terminal `done`. The production hardening path includes persistent event storage, distributed cancellation, bounded retries with jitter, origin-aware rate limits, and provider circuit breakers.

## Security and privacy

- Anonymous access uses opaque per-session tokens and seven-day expiry.
- Never place API keys in `NEXT_PUBLIC_*` variables.
- Raw audio, chain-of-thought, secrets, and unredacted tool inputs are not stored or traced.
- Public ingestion/eval routes must remain disabled unless protected by an admin token.
- This demo is not a substitute for production authentication, audit controls, or data-retention review.

## Deployment

Deploy `frontend` to Vercel with `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_WS_URL`. Create the Render services using `deploy/render.yaml`, set the frontend origin, run `backend/migrations/001_initial.sql`, and configure the Vercel URLs. Hosted voice requires HTTPS/WSS. Render’s native Postgres offering must support the `vector` extension; otherwise use a pgvector-capable provider.

The repository cannot create external Vercel/Render/GitHub resources without account credentials. The deployment manifests and smoke-test instructions are included, but a live URL must be provisioned by an authorized operator.

## Trade-offs and known limitations

- In-memory runtime state makes the local demo immediate but is not multi-instance durable; the SQL schema is ready for a persistent repository implementation.
- Mock STT returns a scripted support utterance and mock TTS emits a synthetic tone. Provider interfaces isolate replacement with real streaming services.
- Browser MediaRecorder output is passed as opaque audio in the demo; production STT needs codec negotiation/transcoding.
- Cost values are estimates based on configured model prices, not billing records.
- Identity, customer records, contracts, and actions are simulated by design.
- The requested Next.js 14 line is pinned to its latest 14.x release. As of this build, npm reports unresolved advisories whose automated fix requires a breaking upgrade to Next.js 16. The app does not use Server Actions, middleware rewrites, remote images, CSP nonces, or custom self-hosted proxying implicated by several advisories; production launch should nevertheless schedule the framework upgrade.

See [LOOM_SCRIPT.md](LOOM_SCRIPT.md) for the deployment walkthrough.
