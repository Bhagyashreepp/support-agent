# AGENTS.md

## Project

This repository is a monorepo for a real-time Customer Support AI Agent.

- `frontend`: Next.js 16 App Router, TypeScript, and Tailwind.
- `backend`: FastAPI, Python 3.11, async I/O, and Pydantic v2.
- Data: PostgreSQL with pgvector through Docker Compose.
- Agent orchestration: a bounded custom state machine; do not introduce an agent framework without explicit approval.
- Providers: LLM, embeddings, STT, and TTS must remain behind interfaces.
- Default OpenAI models: `gpt-4o-mini` and `text-embedding-3-small`.
- Chat transport: SSE. Voice transport: WebSocket with JSON control events and binary audio frames.
- Canonical shared event schema: `shared/events/schema.json`.

## Required Working Practices

- Run lint and tests before finishing any task. Run the smallest relevant checks while iterating and the complete repository check before handoff.
- Never commit secrets. Use `.env.example` with safe placeholders and keep local environment files ignored.
- Keep `MOCK_LLM=true` working at all times. It must require zero provider API keys and remain deterministic in automated tests.
- Use Conventional Commits.
- Update README as you go whenever behavior, configuration, architecture, setup, deployment, or trade-offs change.
- Do not silently skip, stub, or weaken a requested capability. Clearly document intentional demo mocks and unresolved limitations.
- Preserve compatibility with the canonical event schema. Update its fixtures and both backend and frontend contract tests whenever it changes.
- Do not expose private chain-of-thought, secrets, raw credentials, or unredacted customer data in events, logs, traces, or API responses.

## Product Requirements

### Events, Sessions, and Orchestration

- Keep the event envelope sequenced and replayable, persist events, and authenticate sessions with signed session tokens.
- The canonical schema is `shared/events/schema.json`. Any schema change must update its fixtures and backend and frontend contract tests.
- Use the bounded custom state machine. Destructive actions must pass through a `confirm` node and emit `confirmation_required`; do not execute them without explicit user confirmation.
- Simulated `execute_action` operations must support `issue_refund`, `cancel_subscription`, `upgrade_plan`, `create_ticket`, and `service_credit`, remain idempotent, and require confirmation when destructive.
- Store verified identity server-side in `session_facts` so it survives reloads and chat/voice switches.
- Summarize conversation history after a configurable threshold without losing required session facts.

### Voice

- Implement client-side voice activity detection for speech start/end and AudioWorklet capture as 16 kHz PCM.
- Model voice as explicit `idle`, `listening`, `thinking`, `speaking`, and `interrupted` states.
- The fallback order is mandatory: server STT/TTS, then Web Speech API (`SpeechRecognition` and `speechSynthesis`), then text. Web Speech fallback must work when server STT/TTS fails or is toggled off.
- Barge-in must stop playback, record `played_through_ms`, and truncate the persisted assistant message to what was actually spoken.

### Chaos and Resilience

- Provide `POST /api/v1/chaos`, gated by `DEMO_CHAOS_ENABLED`, and a required UI chaos panel for `llm_timeout`, `llm_rate_limit`, per-tool `tool_failure`, `vector_db_down`, `stt_failure`, `tts_failure`, and `slow_response`.
- Every chaos condition must produce an understandable visible fallback in both chat and the observability drawer.
- Use a circuit breaker with half-open recovery for every upstream: LLM, vector DB, STT, TTS, and tools.
- Retries must use exponential backoff with jitter and honor `Retry-After` on HTTP 429 responses.
- Return stable, safe errors to clients. Never expose raw stack traces.

### Retrieval, Corpus, and Guardrails

- Maintain at least 15 policy documents across Free, Pro, and Enterprise tiers with `tier`, `category`, and `version` metadata, including overlapping and tricky rules.
- Keep ingestion checksum-based and chunking heading-aware with overlap.
- Maintain a chunking experiment comparing at least 300/50, 500/100, and 800/150 configurations against the eval set by hit rate. Record results and justification in `docs/chunking-experiments.md` and README.
- Treat retrieved and user-provided text as untrusted: delimit it from instructions, apply prompt-injection detection heuristics, and test adversarial cases.
- Keep reranking optional and configurable. Implement out-of-scope detection in an explicit module.
- Every escalation must create a ticket in required `handoff_summary` data containing `summary`, `reason`, `question`, and retrieved context.

### Demo Data and User Interface

- Seed at least eight mock customers across Free, Pro, and Enterprise and the active, expiring-soon, expired, cancelled, in-dispute, and trial contract states. Each requires an email, `customer_id`, and verification token.
- Provide a Demo accounts helper in the UI, README, and `DEMO_SCRIPT.md`.
- Chat must include an inline identity-verification form when credentials are needed, Regenerate alongside Stop, confirmation cards with Confirm/Cancel, and an escalation banner with the reason and ticket summary.

### Observability and Privacy

- The drawer and traces API must expose a full PII-redacted prompt trace per turn: system prompt, messages, retrieved chunks and scores, tool calls/results, and guardrail decisions.
- Record time-to-first-token; retrieval, per-tool, total, STT, and TTS latency as applicable; interruption count; input/output tokens; and estimated cost from a versioned price table.
- Never record or expose hidden chain-of-thought. Redact PII, secrets, credentials, and sensitive customer content before persistence or display.

### Documentation, Deployment, and Evaluation

- README must include Mermaid diagrams for architecture, chat flow, voice flow with barge-in, and the state machine; a resilience matrix; demo accounts; chunking and real-embedding evaluation results; and documented trade-offs.
- Alternatives considered must cover custom state machine vs LangGraph, pgvector vs Pinecone, SSE vs WebSocket, server STT vs Web Speech, Railway, AWS, realtime provider APIs, WebRTC, simple demo login, and production authentication.
- Maintain `DEMO_SCRIPT.md` as an exact-prompt, exact-credential 5–8 minute Loom script.
- Maintain `docs/DEPLOY.md` for Vercel + Render, free-tier cold starts, database-expiry caveats, and a Neon swap via `DATABASE_URL`.
- Keep `render.yaml` at the repository root; if a custom path becomes necessary, document its Render setting in `docs/DEPLOY.md`.
- Maintain at least 25 evaluation cases spanning in-scope, out-of-scope, adversarial/injection, and tier-edge behavior. Report groundedness, escalation precision/recall, and citation accuracy.
- CI evaluations must run deterministically in mock mode. Also support real-embedding evaluation and record those results in README.
- TODO: Run real-embedding eval, calibrate confidence threshold, update README tables before Phase 7.

## Code Style

### TypeScript / React

- Use strict TypeScript and typed boundaries; avoid `any`.
- Prefer server components by default and client components only where browser state or APIs require them.
- Keep transport parsing, state management, and presentation separate.
- Model events as exhaustive discriminated unions and fail safely on unsupported schema versions.
- Use accessible semantic HTML and test keyboard, focus, loading, error, and reconnect states.

### Python

- Use Python 3.11 type annotations and async APIs for I/O.
- Use Pydantic v2 models at API, provider, tool, and event boundaries.
- Keep API handlers thin; place orchestration in services/state-machine modules.
- Make state transitions explicit, bounded, cancellable, and independently testable.
- Use structured logging and stable error codes. Do not log raw sensitive payloads.

## Testing

- Add or update tests with every behavior change.
- Cover happy paths, invalid input, timeouts, rate limits, cancellation, retries, and injected provider/tool failures.
- Maintain contract tests against `shared/events/schema.json` and its fixtures.
- Test provider-independent behavior primarily with deterministic mocks.
- Any bug fix must include a regression test.
