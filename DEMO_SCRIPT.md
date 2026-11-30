# Phase 3 demo script (5–8 minutes)

All accounts and actions in this script are fake. Start with `make dev` and open the app, or run the CLI commands from `backend`.

1. Show `GET /api/v1/demo-accounts` and select Pro active: `priya.pro@example.test`, customer ID `cus_pro_active`, PIN `333333`.
2. Exact prompt: `Refund my last invoice`.
   Point out that the agent emits a blocked response and runs no account tool because identity is absent.
3. Exact prompt: `Refund my last invoice. email: priya.pro@example.test PIN: 333333`.
   Show verify identity → subscription tier → contract status → tier-filtered docs → confirmation card.
4. Select **Confirm**. Show `confirmation_resolved`, `execute_action`, citations, tokens, and terminal `done`. Explain that the mutation is simulated and idempotent.
5. Exact prompt: `Refund my last invoice. email: dina.dispute@example.test PIN: 555555`.
   Show the disputed-account code gate and specialist ticket escalation.
6. Reconnect the SSE stream with its last event ID and show replay continues with monotonically increasing sequence numbers.
7. Run: `cd backend && python -m app.agent.demo "Refund my last invoice. email: priya.pro@example.test PIN: 333333"`.
   The JSONL event stream demonstrates the same deterministic flow with `MOCK_LLM=true` and no API key.

Do not present demo PINs as production authentication. Production requires a real identity provider, encrypted durable storage, and audited authorization.
