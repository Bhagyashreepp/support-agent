import pytest

from app.evals.agent_routing import CASES, run_case


@pytest.mark.parametrize(("prompt", "intent", "status", "policy"), CASES)
async def test_agent_routing(prompt: str, intent: str | None, status: str, policy: str | None) -> None:
    await run_case(prompt, intent, status, policy)


async def test_ambiguous_request_asks_for_clarification() -> None:
    await run_case("Refund?", "clarify", "completed")


async def test_public_policy_after_blocked_account_request() -> None:
    from uuid import uuid4

    from app.agent.state_machine import AgentRunner
    from app.core.config import Settings
    from app.services.store import MemoryStore

    settings = Settings(mock_llm=True, tool_latency_ms_min=0, tool_latency_ms_max=0)
    store = MemoryStore()
    session = await store.create_session(settings.session_ttl_days, settings.session_secret)
    runner = AgentRunner(store, settings)
    await runner.run(session.id, uuid4(), "Refund my last invoice")
    assert store.events[session.id][-1].payload["status"] == "blocked"
    interaction = uuid4()
    await runner.run(session.id, interaction, "What is the refund policy?")
    events = [event for event in store.events[session.id] if event.interaction_id == interaction]
    assert events[-1].payload["status"] == "completed"
    assert any(event.type == "citation" and event.payload["policy_id"] == "refunds" for event in events)
    assert not session.facts.get("verified_identity")


async def test_mock_pro_sla_uses_one_relevant_chunk() -> None:
    from uuid import uuid4

    from app.agent.state_machine import AgentRunner
    from app.core.config import Settings
    from app.services.store import MemoryStore

    settings = Settings(mock_llm=True, tool_latency_ms_min=0, tool_latency_ms_max=0)
    store = MemoryStore()
    session = await store.create_session(settings.session_ttl_days, settings.session_secret)
    await AgentRunner(store, settings).run(session.id, uuid4(), "What is the Pro SLA?")
    citations = [event.payload for event in store.events[session.id] if event.type == "citation"]
    assert len(citations) == 1
    assert citations[0]["policy_id"] == "sla-pro"
    assert citations[0]["score"] >= settings.rag_confidence_threshold
    answer = "".join(event.payload["delta"] for event in store.events[session.id] if event.type == "token")
    assert answer == f'**Response targets**\n\n{citations[0]["excerpt"]}'
    assert "4 business hours" in answer and "##" not in answer


async def test_service_credit_timing_answers_with_processing_policy() -> None:
    from uuid import uuid4

    from app.agent.state_machine import AgentRunner
    from app.core.config import Settings
    from app.services.store import MemoryStore

    settings = Settings(mock_llm=True, tool_latency_ms_min=0, tool_latency_ms_max=0)
    store = MemoryStore()
    session = await store.create_session(settings.session_ttl_days, settings.session_secret)
    await AgentRunner(store, settings).run(session.id, uuid4(), "How long do service credits take?")
    events = store.events[session.id]
    citations = [event.payload for event in events if event.type == "citation"]
    assert [citation["section"] for citation in citations] == ["Service Credits > Processing time"]
    answer = "".join(event.payload["delta"] for event in events if event.type == "token")
    assert "does not specify how long" in answer
    assert "deadline to submit a request" in answer
    assert events[-1].payload["status"] == "completed"


async def test_disputed_refund_executes_only_ticket_creation() -> None:
    from uuid import uuid4

    from app.agent.state_machine import AgentRunner
    from app.core.config import Settings
    from app.services.store import MemoryStore

    settings = Settings(mock_llm=True, tool_latency_ms_min=0, tool_latency_ms_max=0)
    store = MemoryStore()
    session = await store.create_session(settings.session_ttl_days, settings.session_secret)
    await AgentRunner(store, settings).run(
        session.id, uuid4(), "Refund my last invoice email: dina.dispute@example.test PIN: 555555"
    )
    events = store.events[session.id]
    actions = [
        event.payload["input_summary"]
        for event in events
        if event.type == "tool_start" and event.payload["tool_name"] == "execute_action"
    ]
    assert actions == [{"action": "create_ticket"}]
    assert not any(event.type == "confirmation_required" for event in events)
    assert any(
        event.type == "escalation" and event.payload["reason_code"] == "DISPUTED_ACCOUNT_BLOCKED"
        for event in events
    )
