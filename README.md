# Acme Cloud Support Intelligence

> **Live demo:** _add deployed URL_ · **Repository:** _add public repository URL_ · **Loom:** _add 5–8 minute walkthrough URL_

An observable, real-time support agent for policy-grounded chat and voice. It shares context across channels, runs typed tools through a bounded state machine, pauses destructive work for confirmation, and escalates instead of guessing.

## What the demo proves

- Replayable SSE chat and an authenticated WebSocket voice path share one session, event contract, facts, and orchestration runtime.
- Public policy questions use citations without identity verification. Account-specific questions and action requests require verification. Unclear requests prompt for clarification. Run the 30-case agent routing evaluation with `cd backend && .venv/bin/python -m app.evals.agent_routing`.
- Public questions remain available while an account request awaits verification. **New chat** starts a fresh session without the previous conversation or verified identity.
- Mock public answers quote one relevant policy chunk and cite it only when it meets the configured confidence threshold. Public SLA queries naming a tier use that tier’s SLA.
- Chat shows **Stop** while a turn is active and displays its final status when it ends. **Live steps** collapse when the turn completes and can be expanded.
- A multi-step account workflow verifies identity, checks tier and contract, retrieves policy, asks for confirmation, and executes an idempotent simulated action in a fixed safe order.
- Nineteen versioned policies are ingested with checksums and heading-aware overlap; answers include inspectable citations.
- Prompt-injection, scope, confidence, and groundedness checks fail closed into a ticketed handoff.
- The observability drawer shows redacted prompts, retrieval scores, tools, guardrails, latency, tokens, estimated cost, voice timing, and circuit-breaker state—never hidden chain-of-thought.
- Deterministic mock mode needs no provider key and is the CI/evaluation baseline. All customer records, credentials, and mutations are fake.

## Architecture

```mermaid
flowchart LR
  U[Browser] -->|POST turn| API[FastAPI]
  API -->|replay + live SSE| U
  U <-->|JSON controls + 16 kHz PCM| V[Voice WebSocket]
  API --> SM[Bounded state machine]
  V --> SM
  SM --> G[Guardrails]
  SM --> R[RAG service]
  SM --> T[Typed tool adapters]
  SM --> P[Provider interfaces]
  R --> PG[(PostgreSQL + pgvector)]
  SM --> E[Sequenced event + trace store]
  E --> API
  P --> O[LLM / embeddings / STT / TTS]
```

`shared/events/schema.json` is the canonical, versioned envelope. Events carry an `event_id`, `interaction_id`, per-session monotonic `sequence`, channel, timestamp, type, and typed payload. Python and TypeScript contract tests validate the same fixtures. The client deduplicates IDs, rejects unsupported schema versions safely, and resumes SSE with `Last-Event-ID`.

The SQL/Alembic schema covers customers, sessions, facts, messages, interactions, events, traces, citations, tool executions, idempotency keys, policies/chunks, and evals. The current demo runtime uses the matching in-memory adapter; API restart therefore clears sessions. PostgreSQL/pgvector is active for readiness and production policy ingestion, but session/event/trace durability still needs the SQL repository adapter described under [Known limitations](#known-limitations).

### Chat flow

```mermaid
sequenceDiagram
  actor User
  participant UI as Next.js chat
  participant API as FastAPI + SSE
  participant A as State machine
  participant Tools as Tools / RAG
  User->>UI: Refund my last invoice
  UI->>API: POST message + bearer session token
  API-->>UI: 202 interaction_id
  A-->>UI: sequenced status/tool events
  A->>Tools: verify identity → tier → contract → docs
  Tools-->>A: typed, redacted results
  A-->>UI: confirmation_required
  User->>API: Confirm or Cancel
  API->>A: resume paused interaction
  A->>Tools: idempotent execute_action
  A-->>UI: tokens + citations + done
```

### Voice flow and barge-in

```mermaid
sequenceDiagram
  actor User
  participant B as VAD + AudioWorklet
  participant W as Voice WebSocket
  participant A as Shared state machine
  participant S as STT / sentence TTS
  User->>B: speech
  B->>W: speech_start + 16 kHz PCM + speech_end
  W->>S: transcribe
  W-->>B: partial + final transcript
  W->>A: same session and facts as chat
  A-->>B: steps, citations, cards, response
  A->>S: sentence chunks
  S-->>B: binary PCM + timing events
  User->>B: speaks during playback
  B->>W: interrupt(played_through_ms)
  W-xA: cancel generation and fence stale output
  W-xS: cancel queued audio
  W-->>B: interrupted + truncated persisted message
```

Voice has explicit `idle`, `listening`, `thinking`, `speaking`, and `interrupted` states. Client VAD identifies speech boundaries; an AudioWorklet captures mono 16 kHz PCM. The mandatory fallback order is server STT/TTS → browser `SpeechRecognition`/`speechSynthesis` → text. The browser fallback can also be selected explicitly. Barge-in immediately flushes playback, reports `played_through_ms`, cancels stale generation, and truncates the persisted assistant text to what was played.

### Bounded state machine

```mermaid
stateDiagram-v2
  [*] --> receive
  receive --> classify
  classify --> load_memory
  load_memory --> retrieve
  retrieve --> verify_prerequisites
  verify_prerequisites --> respond: identity required
  verify_prerequisites --> plan_tools: prerequisites met
  plan_tools --> execute_tool
  execute_tool --> observe
  observe --> fetch_docs
  fetch_docs --> escalate: unsupported / unsafe
  fetch_docs --> confirm: destructive action
  fetch_docs --> simulate_action: safe non-destructive action
  confirm --> simulate_action: explicit confirm
  confirm --> respond: cancel
  simulate_action --> verify_answer
  verify_answer --> respond: grounded
  verify_answer --> escalate: ungrounded
  respond --> [*]
  escalate --> [*]
```

The runner enforces an overall deadline, maximum steps, per-node visit limits, cancellation fences, typed boundaries, and terminal `done`. It never uses a free-running agent loop.

## RAG and guardrails

The corpus has 19 policies across Free, Pro, Enterprise, and shared scopes, including overlapping tier rules and an expired refund version. Each manifest entry carries `tier`, `category`, `version`, effective dates, and source metadata. Ingestion is checksum-idempotent, deactivates removed documents, preserves heading paths, and stores chunk configuration. Retrieval filters by tier and effective date before hybrid scoring; optional reranking is controlled by `RAG_RERANKER_ENABLED`.

User and retrieved content is explicitly delimited as untrusted. Separate modules apply:

1. lexical and encoded prompt-injection detection;
2. explicit semantic out-of-scope detection;
3. minimum retrieval confidence;
4. generator-independent groundedness and citation verification;
5. PII/secret redaction before persistence or display.

Any failure escalates without an answer. Every escalation creates a simulated ticket and a `handoff_summary` with `summary`, `reason`, `question`, and retrieved context.

### Chunking experiment

The measured experiment runs the same 33 answerable cases at top-5 across three heading-aware configurations:

| Size / overlap |  Chunks | Mean tokens | Hit rate@5 |       MRR |
| -------------- | ------: | ----------: | ---------: | --------: |
| 300 / 50       |     156 |       175.0 |      0.970 |     0.977 |
| **500 / 100**  | **137** |   **206.2** |  **0.970** | **0.977** |
| 800 / 150      |     118 |       231.4 |      0.970 |     0.977 |

All three tied on retrieval quality. `500/100` is the operational default: 19 fewer index rows than `300/50`, while evidence blocks average 25 tokens shorter than `800/150`. The smaller setting localizes citations better; the larger setting costs less to embed but risks diluting narrow rules. Results, failures, and reproduction commands are in [docs/chunking-experiments.md](docs/chunking-experiments.md).

The deterministic 49-case baseline reports hit-rate@5 **0.939**, groundedness **1.000**, escalation precision/recall **1.000 / 1.000**, guardrail accuracy **0.959**, and citation accuracy **0.970**. Two deliberately retained failures are documented rather than tuned away.

> **Real-embedding status:** the `text-embedding-3-small` path and report output are implemented, but this checkout has no `OPENAI_API_KEY`; no real-provider number is fabricated. Run the commands in [docs/chunking-experiments.md](docs/chunking-experiments.md#real-embedding-results-pending), commit `real-baseline.json` and `real-chunking.json`, then calibrate `RAG_CONFIDENCE_THRESHOLD`. This is the only externally blocked Phase 7a audit item.

## Tool orchestration and ordering rules

Typed tools are `verify_identity`, `get_subscription_tier`, `get_contract_status`, `fetch_tier_docs`, and `execute_action`. `execute_action` supports `issue_refund`, `cancel_subscription`, `upgrade_plan`, `create_ticket`, and `service_credit`.

The non-negotiable order is:

1. Classify scope/injection before account access.
2. Verify identity before customer-specific reads; store verified identity server-side in session facts.
3. Fetch tier before contract; both must precede tier-scoped policy retrieval.
4. Apply contract/tier permissions before proposing an action.
5. Pause destructive actions at `confirm` and emit `confirmation_required`; only the matching, unexpired Confirm resumes execution. Cancel never executes.
6. Supply a stable idempotency key to every write. Reads may retry; a write retries only when idempotent.
7. Verify answer grounding after tool execution. Unsupported output becomes a ticketed escalation.

Older history is summarized after `SUMMARY_THRESHOLD_MESSAGES` without discarding verified facts.

## Resilience matrix

All upstreams have timeouts, bounded exponential backoff with jitter, `Retry-After` handling, and closed/open/half-open breakers. `POST /api/v1/chaos` is authenticated, session-scoped, gated by `DEMO_CHAOS_ENABLED`, and deliberately returns 404 when disabled.

| Failure          | Detection                              | Fallback                                           | User-visible message                                                    |
| ---------------- | -------------------------------------- | -------------------------------------------------- | ----------------------------------------------------------------------- |
| LLM timeout      | call timeout + breaker failure         | bounded retry, then safe handoff                   | “The assistant timed out… a specialist can continue.”                   |
| LLM 429          | typed rate-limit error + `Retry-After` | honor server delay, retry, then handoff            | “The assistant is temporarily busy…”                                    |
| Vector DB down   | retrieval exception / chaos span       | no ungrounded answer; create ticket                | “Policy retrieval is unavailable; I won’t guess.”                       |
| Tool failure     | typed tool error + breaker             | retry idempotent operation; never duplicate action | “I couldn’t complete that dependency safely… no action was duplicated.” |
| STT failure      | server voice error                     | Web Speech recognition, then text                  | “Server transcription failed; using browser speech.”                    |
| TTS failure      | server voice error                     | browser synthesis, then readable text              | “Server audio failed; the answer is still available as text.”           |
| Slow response    | latency threshold / injected span      | remain cancellable; stream progress                | “This response is taking longer than usual.”                            |
| Open circuit     | breaker rejects call                   | fail fast until half-open probe succeeds           | dependency-specific safe fallback above                                 |
| SSE/network loss | stream error / heartbeat lapse         | cursor-based exponential reconnect + replay        | “Reconnecting to your session…”                                         |
| Expired token    | HTTP 401                               | offer a clean new session                          | “Session expired.”                                                      |

The **Chaos lab** exposes LLM timeout/rate limit, per-tool failure, vector DB down, STT/TTS failure, and slow response. Each condition appears in chat/voice and as a marked resilience span in **Observe**.

## Observability, privacy, and cost

The authenticated traces API and drawer expose the safe system prompt, messages sent, retrieved chunks/scores, tool calls/results/timings, guardrail decisions, final answer, breaker snapshots, and chaos markers. Metrics include first status/token proxy, retrieval, every tool, total, STT, TTS, first audio, and interruption count.

Each LLM call records model, input/output tokens, and estimated USD cost. Turn and session totals are computed from the versioned price table in `deploy/prices.json` and labeled **estimate**, not billing data. Redaction happens at the trace persistence boundary. Raw credentials, tokens, full customer identifiers, sensitive customer content, audio, stack traces, and hidden chain-of-thought are never stored or returned.

## Demo accounts

Open **Demo accounts** in the header, choose an account, then use the inline verification form. These PINs are public fixtures, not authentication guidance.

| Tier       | Customer ID         | Email                           | PIN      | Contract      |
| ---------- | ------------------- | ------------------------------- | -------- | ------------- |
| Free       | `cus_free_active`   | `freya.free@example.test`       | `111111` | active        |
| Free       | `cus_free_trial`    | `taylor.trial@example.test`     | `222222` | trial         |
| Pro        | `cus_pro_active`    | `priya.pro@example.test`        | `333333` | active        |
| Pro        | `cus_pro_expiring`  | `evan.expiring@example.test`    | `444444` | expiring soon |
| Pro        | `cus_pro_dispute`   | `dina.dispute@example.test`     | `555555` | in dispute    |
| Enterprise | `cus_ent_active`    | `elena.enterprise@example.test` | `666666` | active        |
| Enterprise | `cus_ent_expired`   | `xavier.expired@example.test`   | `777777` | expired       |
| Enterprise | `cus_ent_cancelled` | `casey.cancelled@example.test`  | `888888` | cancelled     |

The exact reviewer walkthrough is [DEMO_SCRIPT.md](DEMO_SCRIPT.md).

**New chat** opens a fresh session in the same chat pane. During generation, **Stop** replaces the send arrow. The composer shows **Stopping…** immediately and **Cancelled** once cancellation is confirmed. After the request ends, the send arrow and **Regenerate** are available again.

Completed confirmation cards stay with their original action response in the transcript, including after refresh.
The identity form resumes the most recent request that was blocked for verification.
When a disputed account requests a refund, Live steps shows **Creating specialist ticket…** for the handoff.

**Voice → Simulate** sends one scripted utterance and mutes microphone input until you click **Unmute**. If server speech generation fails, the app plays the reply through browser speech synthesis when available and keeps the reply in chat.

Use **Browser speech** in mock mode to transcribe your own words. If browser recognition fails, the voice panel shows the reason reported by the browser when available. You can continue by typing the question in chat.

The Service Credit Policy distinguishes the Pro request deadline from processing time. The demo policy specifies no fixed review or posting timeline.

During browser speech playback, the app pauses recognition to prevent the assistant's audio from becoming a new question. Recognition resumes after playback if the microphone is unmuted.

## Local setup

Requirements: Docker Desktop, or Python 3.11 and Node 24.

```bash
cp .env.example .env
make setup
make db-up
make migrate
make ingest
make dev
```

With the sample `.env`, open `http://localhost:13000`. The API is at `http://localhost:18000` with OpenAPI at `/docs`. `MOCK_LLM=true` is deterministic and needs no keys.

| Variable | Sample value | Used by |
| --- | --- | --- |
| `FRONTEND_PORT` | `13000` | Browser-facing Next.js port |
| `API_PORT` | `18000` | Browser-facing FastAPI port |
| `POSTGRES_PORT` | `55432` | Host PostgreSQL port for native migration and ingestion |
| `CORS_ORIGINS_RAW` | `http://localhost:13000` | Backend allowlist for browser origins |
| `NEXT_PUBLIC_API_URL` | `http://localhost:18000` | Build-time browser URL for HTTP and SSE |
| `NEXT_PUBLIC_WS_URL` | `ws://localhost:18000` | Build-time browser URL for voice |

When changing a port, update its dependent URLs. Set `DATABASE_URL` to the published PostgreSQL port for native tools. The backend container connects to `db:5432` and its image builds a deterministic mock policy index from the bundled corpus. Compose passes the browser URLs as build arguments and runs the standalone Next.js server. Rebuild the frontend after changing either public URL.

For native terminals:

```bash
make backend   # terminal 1
make frontend  # terminal 2
```

To run a browser smoke test against the running Compose stack, run `cd frontend && PLAYWRIGHT_BASE_URL=http://localhost:13000 npm run test:e2e -- -g "refund and service-credit"`.

Set `DEMO_CHAOS_ENABLED=true` to expose the Chaos lab endpoint. Real providers require `MOCK_LLM=false` plus `OPENAI_API_KEY`; provider model names remain configurable. Never place secrets in `NEXT_PUBLIC_*`.

## Testing and evaluation

```bash
make check     # Ruff, ESLint, Prettier, TypeScript, pytest, Vitest, Next build
make eval      # deterministic 49-case mock baseline
cd backend && .venv/bin/python -m app.evals.chunking_experiment
cd frontend && npm run test:e2e  # requires running app/browser dependencies
```

Backend pytest builds a temporary mock policy index from the checked-in corpus, so it works from a fresh checkout without keys or a local ingestion step. Contract tests validate `shared/events/schema.json` against the shared fixtures in both languages. Unit/integration coverage includes confirmation and idempotency, cancellation and limits, retries/rate limits/timeouts, half-open recovery, every chaos mode, trace redaction/cost, voice fallback, and barge-in truncation. CI evaluation remains deterministic in mock mode. Real-embedding commands and thresholds are documented in [docs/chunking-experiments.md](docs/chunking-experiments.md).

## Deployment

The root [render.yaml](render.yaml) is the canonical Render Blueprint: it builds the non-root backend image with WebSocket support, provisions PostgreSQL/pgvector, applies migrations at container startup, and configures a liveness check. Deploy `frontend/` to Vercel using [frontend/vercel.json](frontend/vercel.json). Hosted voice requires HTTPS/WSS. The pre-push checklist, exact CORS setup, protected post-deploy ingestion command, rate limits, cold starts, database-expiry caveats, and Neon `DATABASE_URL` swap are in [docs/DEPLOY.md](docs/DEPLOY.md).

## Alternatives considered

| Decision        | Chosen                             | Alternative and why not now                                                                                                                                                                                             |
| --------------- | ---------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Orchestration   | bounded custom state machine       | **LangGraph** adds useful persistence/graph tooling, but obscures a small safety-critical transition set and adds framework coupling.                                                                                   |
| Vector store    | **pgvector** with PostgreSQL       | **Pinecone** scales independently but adds a service, cost, network hop, and metadata consistency problem for this demo.                                                                                                |
| Chat transport  | **SSE**                            | **WebSocket** is bidirectional but unnecessary for server-streamed chat; SSE gives HTTP auth/reconnect semantics.                                                                                                       |
| Voice transport | **WebSocket**                      | SSE cannot carry bidirectional binary audio.                                                                                                                                                                            |
| Speech          | server STT/TTS first               | **Web Speech** varies by browser/privacy behavior, so it is the fallback, not the sole path.                                                                                                                            |
| Hosting         | Vercel + Render                    | **Railway** is simpler for a single project but offers less explicit frontend/API separation here. **AWS** offers production controls and scale at much higher setup/ops cost.                                          |
| Realtime model  | request/stream provider interfaces | A **realtime provider API** can reduce latency but increases provider coupling and complicates deterministic replay/tool safety.                                                                                        |
| Media transport | WebSocket PCM                      | **WebRTC** improves jitter/echo handling but adds signaling, TURN, codec, and testing complexity beyond this demo.                                                                                                      |
| Demo identity   | email/customer ID + fixture PIN    | **Simple demo login** is transparent and reproducible but not secure. **Production authentication** should use an IdP, short-lived server sessions, MFA/recovery, RBAC, encryption, audit logs, and retention controls. |

## Known limitations

- Runtime sessions, events, traces, confirmations, and facts use an in-memory adapter. Restart loses them and multi-instance deployment is unsafe until the SQL repository is wired; the schema already exists.
- Real-embedding evaluation and confidence calibration are blocked on provider credentials; only measured deterministic results are claimed.
- Business systems and all mutations are simulated. Demo PINs are public fixtures.
- Mock STT returns scripted speech and mock TTS produces synthetic audio; real-browser codec and acoustic behavior varies.
- Browser Web Speech support is strongest in Chromium and may use browser-vendor services.
- Costs are estimates from a checked-in price table, not invoices.
- The frontend uses Next.js 16 and React 19 and keeps webpack for development and production builds. Run `npm audit --omit=dev` from `frontend/` before hosting a public demo.

## What I would do with more time

1. Implement the async SQL repository and transactional event sequence allocation; add Redis fan-out for multi-instance SSE/voice.
2. Run and commit real-embedding baselines, calibrate confidence by category, add a learned reranker, and expand conflict/multi-policy evals.
3. Replace demo identity and tools with audited IdP/business integrations, fine-grained authorization, retention controls, and encrypted secrets.
4. Add WebRTC/Opus, echo cancellation, regional media workers, and device/browser acoustic tests.
5. Load-test reconnect/replay, chaos recovery, and voice concurrency; add SLO dashboards and alerting.
6. Upgrade the frontend framework major, add CSP/security headers, dependency scanning, and a formal threat model.

## Requirement audit

The line-by-line four-area Phase 7a audit, including evidence links and the one credential-blocked item, is in [docs/phase-7a-audit.md](docs/phase-7a-audit.md).
