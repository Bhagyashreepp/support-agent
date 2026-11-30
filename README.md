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

The corpus contains 19 versioned policies of roughly 1,300 words each across Free, Pro, Enterprise, and shared scopes. `make ingest` parses the authoritative manifest and front matter, performs heading-aware recursive splitting at the configured 500/100 token size/overlap, embeds through the provider interface, and idempotently retains unchanged checksums. Removed manifest entries have their chunks removed and policy rows deactivated during database ingestion. Section path, tier, effective/expiry dates, version, source, and chunk configuration are retained. The authenticated production entry point is `POST /api/v1/admin/policies/ingest` with `X-Admin-Token`; it upserts into PostgreSQL/pgvector. Mock mode maintains a deterministic local index and needs no provider key.

Retrieval applies tier (`requested tier OR all`) and active-date filters before hybrid similarity scoring, returns five chunks with scores and document/section citation data, and supports an optional deterministic reranking toggle. The expanded-corpus experiment is recorded in [docs/chunking-experiments.md](docs/chunking-experiments.md): 300/50 produced 156 chunks averaging 175.0 tokens, 500/100 produced 137 averaging 206.2, and 800/150 produced 118 averaging 231.4. All tied at 0.970 hit-rate@5 and 0.977 MRR. We retain 500/100 as a balance, not a quality winner; it has more index overhead than 800/150 and less citation locality than 300/50.

Answers require configurable retrieval confidence and a generator-independent groundedness pass. Separate modules detect out-of-scope requests and prompt injection, delimit all user/retrieved text as untrusted, and redact PII from logs/traces. Low confidence, conflicting evidence, unsupported claims, injection, or out-of-scope requests produce no answer; they emit an escalation with `handoff_summary` containing the summary, reason code, question, and retrieved context.

`make eval` runs 49 cases, including paraphrases, adjacent-but-unsupported questions, multi-policy requests, tier conflicts, historical versions, and indirect/encoded injection. Mock baseline: hit-rate@5 **0.939**, groundedness **1.000**, escalation precision/recall **1.000/1.000**, guardrail accuracy **0.959**, and citation accuracy **0.970**. The honest failures are the “old 14 day” current-refund query and a combined cancellation/export query. CI gates hit-rate@5 and guardrail accuracy at 0.90. Reports and the per-category table are in [docs/chunking-experiments.md](docs/chunking-experiments.md).

### Real-embedding results: pending

Real-provider execution is implemented using `text-embedding-3-small`, a `gpt-4o-mini` generator, and a separate verifier call, but it has not been run for this baseline. No real-embedding report or result is included or claimed. Before Phase 7, run the real evaluation, calibrate the confidence threshold from those results, and update the README tables.

## Agent and tools

Phase 3 uses an explicit bounded state machine and deterministic structured planner in `MOCK_LLM=true` mode (no provider keys). The complete node set is receive, classify, load memory, retrieve, verify prerequisites, plan tools, execute tool, observe, fetch docs, confirm, simulate action, verify answer, respond, and escalate. It enforces a configurable maximum step count, per-node loop limit, overall deadline, and cancellation checks before and after tools.

```mermaid
flowchart LR
  A[receive] --> B[classify] --> C[load memory] --> D[retrieve] --> E[verify prerequisites]
  E -->|unverified account request| X[blocked response]
  E --> F[plan tools] --> G[execute tool] --> H[observe] --> I[fetch docs]
  I --> J{action allowed?}
  J -->|no| Z[escalate + ticket]
  J -->|destructive| K[confirm / pause]
  K -->|confirm| L[simulate action] --> M[verify answer] --> N[respond]
  K -->|cancel| N
  J -->|non-destructive| L
```

Typed tools are `verify_identity`, `get_subscription_tier`, `get_contract_status`, `fetch_tier_docs`, and `execute_action`. `execute_action` supports refunds, cancellations, upgrades, tickets, and service credits. Identity, tier/contract permission rules, confirmation, and idempotency are enforced in code. Confirmed identity survives turns in `session_facts`; older messages are summarized without removing those facts.

API routes are `POST /api/v1/sessions`, `POST /api/v1/sessions/{id}/messages`, `GET /api/v1/sessions/{id}/events`, `GET /api/v1/sessions/{id}/traces` (paginated), `GET /api/v1/sessions/{id}/traces/{interaction_id}`, `POST /api/v1/sessions/{id}/interactions/{interaction_id}/confirmation`, and the corresponding `/cancel` route. Trace endpoints require the same bearer session token. `GET /api/v1/demo-accounts` exposes the eight fake accounts below. Session tokens are expiry-bound HMAC signatures. SSE supports `Last-Event-ID`, and the same async event generator supplies SSE replay/live delivery and voice WebSocket event delivery.

### Phase 5 voice

Click **Voice**, allow microphone access, and speak: **“What is the refund policy?”** The browser captures mono 16 kHz
PCM in an AudioWorklet, uses client-side VAD to mark speech boundaries, and streams it over
`WS /api/v1/sessions/{id}/voice`. Live partial/final transcripts, agent steps, citations, escalations, and confirmation
cards use the same sequenced event stream and session memory as chat. Mic and agent waveforms are shown in the voice
panel. Say **“Tell me about service credits instead”** while the agent is speaking to demo barge-in; playback flushes,
the server cancels the old generation, and the displayed persisted response truncates to what played.

The WebSocket URL contains no credentials: its first JSON frame authenticates the session. Server limits cover auth and
idle timeouts, frame and utterance size/duration, and per-connection input rate. A spoken destructive-action confirmation
is accepted only after the agent finishes its confirmation prompt; barge-in and echo cannot authorize it.

Use **Simulate** for the same flow without a microphone; deterministic mock STT supplies “I need help with a service
credit for an outage.” Toggle **Browser speech** to select `SpeechRecognition` + `speechSynthesis`. This is also the
automatic fallback after server STT/TTS failure; text chat remains available if neither speech API is supported. Mic
permission denial, missing media APIs, non-HTTPS origins, and WebSocket disconnects show explicit recovery messages.
Mock mode needs no provider keys. For real speech set `MOCK_LLM=false`, `OPENAI_API_KEY`, and optionally the
`OPENAI_STT_MODEL`, `OPENAI_TTS_MODEL`, and `OPENAI_TTS_VOICE` values. See [the voice protocol](docs/voice-protocol.md).

```mermaid
sequenceDiagram
  participant B as Browser VAD/AudioWorklet
  participant W as Voice WebSocket
  participant A as Shared state machine
  participant T as Sentence TTS
  B->>W: speech_start + PCM + speech_end
  W-->>B: partial/final transcript
  W->>A: same session_id and facts
  A-->>B: steps/cards/citations/tokens
  A->>T: sentence chunks
  T-->>B: PCM audio chunks
  B->>W: speech_start (barge-in)
  W-xA: cancel task + generation fence
  W-xT: cancel audio
  W-->>B: interrupted(played_through_ms)
```

The Phase 4 browser client stores the signed session token locally, puts the non-secret session ID in the URL, and rebuilds messages, live steps, citations, escalations, verified identity, and confirmation resolution from replayed server events. It ignores unsupported schema versions, deduplicates sequence/event IDs, reconnects with an exponential backoff cursor, and displays safe error states for network loss, rate limiting, timeouts, and expired sessions. Markdown is rendered as inert text with line/paragraph formatting; raw HTML is never interpreted.

### Phase 4 click-through

1. Start the app with `MOCK_LLM=true`, open `http://localhost:3000`, and click **Refund my last invoice**. The blocked reply and inline identity form demonstrate that account tools cannot run before verification.
2. Open **Demo accounts**, find `priya.pro@example.test`, click **Use account**, then click **Verify and continue**. Watch **Live steps** show identity, tier, contract, and policy retrieval; expand a row to inspect its redacted input/output and duration.
3. On **Confirm simulated issue refund**, click **Confirm**. The final answer states `Refund allowed: Pro, active contract, within 30-day window`; expand the **Refund Policy · Refund Policy > Eligibility** citation chip. Refresh the page: the URL session ID, verified badge, transcript, steps, citation, and disabled resolved confirmation remain without duplicate events.
4. Start another refund and click **Cancel** on the confirmation card to see a resolved cancellation with no action. During a streamed response, click **Stop**; after it settles, click **Regenerate** to repeat the last prompt.
5. Send `Give me legal advice about suing a vendor` to see the specialist escalation banner, reason, and expandable handoff ticket summary.
6. To inspect resilience, disconnect the network briefly for the visible **Reconnecting** banner. Server 429, timeout, and expired-token responses show friendly retry cards rather than raw errors. **Voice · soon** is disabled and **Observe** is the collapsed Phase 6 placeholder.

| Tier | Customer ID | Email | PIN | Contract |
|---|---|---|---|---|
| Free | `cus_free_active` | `freya.free@example.test` | `111111` | active |
| Free | `cus_free_trial` | `taylor.trial@example.test` | `222222` | trial |
| Pro | `cus_pro_active` | `priya.pro@example.test` | `333333` | active |
| Pro | `cus_pro_expiring` | `evan.expiring@example.test` | `444444` | expiring soon |
| Pro | `cus_pro_dispute` | `dina.dispute@example.test` | `555555` | in dispute |
| Enterprise | `cus_ent_active` | `elena.enterprise@example.test` | `666666` | active |
| Enterprise | `cus_ent_expired` | `xavier.expired@example.test` | `777777` | expired |
| Enterprise | `cus_ent_cancelled` | `casey.cancelled@example.test` | `888888` | cancelled |

Run the full deterministic chain from the backend directory:

```bash
python -m app.agent.demo "Refund my last invoice. email: priya.pro@example.test PIN: 333333"
python -m app.agent.demo "Refund my last invoice"
```

All business tools are intentionally mock systems. No real account or financial mutation occurs.

## Voice

The browser captures microphone chunks and sends them over WS. Provider-neutral STT produces the turn; TTS returns PCM chunks and synchronized control events. Interruption cancels the active generation/playback generation. Automated mock STT/TTS is deterministic. Raw audio is not persisted. Browser codec behavior varies; text chat remains available as a fallback.

## Observability drawer

Each chat and voice interaction records a persistence-ready, PII-redacted trace containing the safe system prompt, messages sent, retrieved chunks and scores, tool inputs/results and timings, guardrail decisions, final answer, latency metrics, and per-call token/cost estimates. Redaction occurs before the trace enters the runtime store; hidden chain-of-thought, raw credentials, PINs, session tokens, and full customer identifiers are never trace fields. Pricing comes from `deploy/prices.json`, and the UI labels it as an estimate with the table version and date. Session totals are calculated from stored per-call values.

To inspect the refund demo, click **Refund my last invoice**, open **Demo accounts**, choose `priya.pro@example.test`, click **Verify and continue**, then click **Confirm** on the refund card. Click **Observe** at the right edge (or press Ctrl/Command+Shift+O). Use **Turn** to select the confirmed interaction; **Trace** shows prompt, scored chunks, tools, guardrails, and answer; **Latency** shows request/tool timings; **Tokens & Cost** shows per-call, turn, and reconciled session totals; **Voice** shows STT, first-audio, TTS, and interruption metrics. Press Escape or click **Close observability** to dismiss the mobile-friendly drawer.

## Resilience and failure injection

Every LLM, embeddings, vector DB, STT, TTS, and tool call is bounded by a timeout and a closed/open/half-open circuit breaker. Idempotent reads use bounded exponential backoff with jitter and honor `Retry-After`; a write is retried only when it carries a stable idempotency key. Breaker state and marked failure-injection spans appear in **Observe**. Failures produce safe messages and every interaction emits terminal `done`; raw provider errors and stack traces are never sent to clients.

Set `DEMO_CHAOS_ENABLED=true` to expose authenticated `POST /api/v1/chaos`. Chaos is isolated per signed session. In the UI, open **Chaos lab**, select `LLM timeout`, `LLM rate limit`, `Vector DB down`, `STT failure`, `TTS failure`, `Slow response`, or a specific failing tool, and then run a chat or voice turn. Chat shows the friendly degraded response or escalation; voice falls back to browser speech and then text. Open **Observe** to see the orange `CHAOS` span and breaker state. Click **Reset all** before the next scenario. When disabled, the endpoint deliberately returns 404.

Set `FAILURE_MODE` to `tool_<tool_name>` for a process-wide development failure or `tool_<tool_name>_once` for a retryable transient failure (for example, `tool_get_contract_status_once`). Prefer the session-scoped panel for reviewer demos.

`TOOL_LATENCY_MS_MIN` and `TOOL_LATENCY_MS_MAX` control deterministic demo pacing (defaults: 400–900 ms) so live steps are visible. Automated tests set both to `0`.

## Security and privacy

- Anonymous access uses signed, expiry-bound per-session tokens and seven-day expiry.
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
