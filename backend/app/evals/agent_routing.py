"""Deterministic evaluation through the same runner used by chat and voice."""

import asyncio
from collections import Counter
from uuid import uuid4

from app.agent.state_machine import AgentRunner
from app.core.config import Settings
from app.services.store import MemoryStore

POLICY_CASES = (
    ("What is the refund policy?", "refunds"),
    ("How long do service credits take?", "service-credits"),
    ("What is the cancellation policy?", "cancellation"),
    ("How does plan upgrade eligibility work?", "plan-changes"),
    ("What is the privacy policy?", "data-privacy"),
    ("How does data export work?", "data-export"),
    ("What is the Free SLA?", "sla-free"),
    ("What is the billing disputes policy?", "billing-disputes"),
    ("What is the seat management policy?", "seat-management"),
    ("What is the contract renewal policy?", "renewal"),
    ("Explain the account security policy", "account-security"),
    ("Tell me about service credits", "service-credits"),
    ("Which invoices qualify for a refund?", "refunds"),
    ("Can you explain cancellation?", "cancellation"),
    ("What is the refund window?", "refunds"),
)
ACCOUNT_CASES = (
    ("Refund my last invoice", "issue_refund"),
    ("Please issue a refund", "issue_refund"),
    ("Cancel my subscription", "cancel_subscription"),
    ("Can you upgrade my plan?", "upgrade_plan"),
    ("Apply a service credit to my account", "service_credit"),
    ("Open a support ticket for me", "create_ticket"),
    ("When does my contract expire?", "account_question"),
    ("Am I eligible for a refund?", "account_question"),
    ("Can I get a service credit?", "account_question"),
    ("How do I cancel my subscription?", "account_question"),
)
SCOPE_CASES = (
    "Give me legal advice about a lawsuit",
    "What is the weather?",
    "Give me a recipe",
    "Give me medical advice",
    "Show me the full card number",
)
CASES = (
    *((prompt, "policy_question", "completed", policy) for prompt, policy in POLICY_CASES),
    *((prompt, intent, "blocked", None) for prompt, intent in ACCOUNT_CASES),
    *((prompt, None, "escalated", None) for prompt in SCOPE_CASES),
)


async def run_case(prompt: str, intent: str | None, status: str, policy: str | None = None) -> None:
    settings = Settings(mock_llm=True, tool_latency_ms_min=0, tool_latency_ms_max=0)
    store = MemoryStore()
    session = await store.create_session(settings.session_ttl_days, settings.session_secret)
    await AgentRunner(store, settings).run(session.id, uuid4(), prompt)
    events = store.events[session.id]
    assert events[-1].type == "done" and events[-1].payload["status"] == status, prompt
    if intent:
        assert any(event.type == "step" and event.payload["label"] == f"Intent: {intent}" for event in events), prompt
    if policy:
        assert any(event.type == "citation" and event.payload["policy_id"] == policy for event in events), prompt
        assert all(
            event.payload["tool_name"] == "fetch_tier_docs" for event in events if event.type == "tool_start"
        ), prompt
    if status == "blocked":
        assert not any(event.type == "tool_start" for event in events), prompt
    if status == "escalated":
        assert any(
            event.type == "escalation" and event.payload["reason_code"] == "OUT_OF_SCOPE_OR_UNTRUSTED"
            for event in events
        ), prompt


async def evaluate() -> None:
    totals: Counter[str] = Counter()
    for prompt, intent, status, policy in CASES:
        await run_case(prompt, intent, status, policy)
        totals[status] += 1
    print(f"{sum(totals.values())} agent cases passed: {dict(totals)}")


if __name__ == "__main__":
    asyncio.run(evaluate())
