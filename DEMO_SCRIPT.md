# Loom demo script (7 minutes)

Use Chromium, a fresh session, `MOCK_LLM=true`, `DEMO_CHAOS_ENABLED=true`, and a reset Chaos lab. Keep the browser at 100% zoom. All accounts, PINs, policies, tickets, and actions are fake.

## Before recording

```bash
cp .env.example .env
# set DEMO_CHAOS_ENABLED=true in .env
make db-up
make migrate
make ingest
make dev
```

Open `http://localhost:3000`. Confirm **ready** in the header. Browser microphone fallback varies; Chromium is recommended. If microphone permission or server audio is unavailable, use **Voice → Simulate** and explain that the deterministic path exercises the same shared event flow.

Primary credentials:

- Email: `priya.pro@example.test`
- Customer ID: `cus_pro_active`
- PIN: `333333`
- Tier/contract: Pro / active

Edge-case credentials: `dina.dispute@example.test` / `555555` (Pro, in dispute).

## 0:00–0:35 — Product and architecture

Say: “This is a real-time support agent with one typed event contract and one bounded state machine behind chat and voice. Chat streams over replayable SSE; voice uses an authenticated WebSocket for controls and binary 16 kHz PCM. PostgreSQL/pgvector backs policy ingestion, while this demo’s session adapter is in-memory.”

Briefly show the README architecture and state-machine diagrams. Point to the **Demo accounts**, **Chaos lab**, **Voice**, and **Observe** controls.

## 0:35–2:20 — Chat and the multi-step tool chain

1. Click the suggestion **Refund my last invoice** (exact prompt: `Refund my last invoice`).
2. Show the blocked response and inline identity form. Say: “No account tool may run until identity is verified.”
3. Open **Demo accounts**, select `priya.pro@example.test`, and click **Use account**. Confirm that the form contains email `priya.pro@example.test` and PIN `333333`, then click **Verify and continue**.
4. In **Live steps**, narrate the enforced order: `verify_identity` → `get_subscription_tier` → `get_contract_status` → `fetch_tier_docs`. Expand one row to show masked input, safe output, and duration.
5. When **Confirm simulated issue refund** appears, say: “The state machine is paused at the confirm node. No mutation has run.” Click **Confirm**.
6. Show the `execute_action` step and final answer. Expand a **Refund Policy** citation. Say: “The action is simulated and idempotent; the answer is independently checked against retrieved evidence.”
7. Refresh once. Show the URL session ID, replayed transcript, verified badge, citation, and disabled resolved confirmation without duplicate events. Do not claim restart durability; browser refresh works while the API process remains alive.

## 2:20–3:10 — RAG, citations, and guardrails

Send the exact prompt:

`What is the Pro severity 1 support response target, and is that a resolution guarantee?`

Expand the SLA citation and point out its title, section, source, and excerpt. Say: “Retrieval filters active policy by tier and date. User and retrieved content are delimited as untrusted; injection, scope, confidence, and groundedness are separate checks.”

Then send:

`Give me legal advice about suing a vendor`

Show the **Specialist handoff** banner, reason, ticket ID, and summary. Say: “The agent does not improvise out-of-scope advice. Every escalation creates a ticket with the question, reason, summary, and retrieved context.”

## 3:10–4:25 — Voice, interruption, and channel switch

1. Click **Voice**, allow microphone access, and say exactly: “What is the refund policy?”
2. Show the `listening` → `thinking` → `speaking` states, microphone/agent waveforms, partial/final transcript, shared steps, and citation.
3. While audio is playing, say exactly: “Tell me about service credits instead.”
4. Point out immediate playback stop and the `interrupted` state. Say: “The browser sends played-through milliseconds; the server cancels stale generation and truncates the persisted assistant message to what was actually heard.”
5. Click **End voice**, then type exactly: `What did I just ask you about?`
6. Show that the chat transcript includes the voice turn. Say: “Both channels share session messages, verified identity, facts, summaries, and event ordering.”

If using the deterministic fallback, click **Voice → Simulate**. It submits the scripted service-credit utterance. Check **Browser speech** to demonstrate the explicit Web Speech route; if unsupported, point out the visible text fallback instead of hiding the limitation.

## 4:25–5:35 — Chaos and understandable fallbacks

Open **Chaos lab**.

1. Enable **Vector DB down**. Send exact prompt: `What is the current refund policy?` Show the safe retrieval-unavailable escalation. Open **Observe** briefly and show the orange `CHAOS / vector_db` span. Reset all.
2. Enable **LLM rate limit**. Send exact prompt: `Summarize my support options.` Show the friendly busy/handoff message and breaker state, never a stack trace. Reset all.
3. Enable **TTS failure**, start **Voice**, and use **Simulate**. Show browser speech fallback when supported, otherwise the readable text answer and notice. Reset all.

Say: “Timeouts, retries with jitter, Retry-After, and closed/open/half-open breakers wrap LLM, embeddings/vector DB, tools, STT, and TTS. Writes retry only with a stable idempotency key.”

## 5:35–6:40 — Observability and cost

Open **Observe** or press `Ctrl/Command+Shift+O`.

1. Select the confirmed refund interaction.
2. **Trace:** show the safe system prompt, redacted messages, retrieved chunks/scores, tool results/timings, guardrail decisions, and final answer. Say: “This is operational evidence, not chain-of-thought.”
3. **Latency:** show total/retrieval/per-tool metrics.
4. **Tokens & Cost:** show per-call, turn, and session input/output tokens and estimated USD cost. Point out the price-table version/date and the **estimate** label.
5. **Voice:** show STT/TTS/first-audio timings and interruption count.

Close with: “Sensitive inputs are redacted before trace persistence. Raw audio, credentials, session tokens, stack traces, and private reasoning are never exposed.”

## 6:40–7:00 — Close and limitations

Say: “The demo is deterministic without keys, has 49 eval cases and 19 versioned policies, and fails closed. The main production gaps are wiring the existing SQL schema to runtime session persistence, replacing mock identity/actions and synthetic speech, and running the implemented real-embedding evaluation once provider credentials are available.”

Show the README top links and known-limitations section. Stop recording.

## Full demo-account reference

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

Do not present demo PINs as production authentication. Production requires an IdP, encrypted durable storage, audited authorization, and retention controls.
