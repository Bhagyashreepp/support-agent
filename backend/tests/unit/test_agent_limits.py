import asyncio
from uuid import uuid4

import pytest

from app.agent.state_machine import AgentRunner, AgentState
from app.core.config import Settings
from app.services.store import MemoryStore


@pytest.mark.asyncio
async def test_max_step_limit_stops_safely() -> None:
    store = MemoryStore()
    settings = Settings(agent_max_steps=5)
    session = await store.create_session(1, settings.session_secret)
    interaction = uuid4()
    await AgentRunner(store, settings).run(session.id, interaction, "Refund invoice email: priya.pro@example.test pin: 333333")
    assert any(event.type == "error" and event.payload["code"] == "MAX_STEPS" for event in store.events[session.id])
    assert not store.actions


@pytest.mark.asyncio
async def test_loop_limit_is_enforced() -> None:
    store = MemoryStore()
    settings = Settings(agent_max_node_visits=1)
    session = await store.create_session(1, settings.session_secret)
    runner = AgentRunner(store, settings)
    interaction = uuid4()
    await runner._step(session.id, interaction, AgentState.RECEIVE, "running", "first", "chat")
    with pytest.raises(RuntimeError, match="LOOP_DETECTED"):
        await runner._step(session.id, interaction, AgentState.RECEIVE, "running", "again", "chat")


@pytest.mark.asyncio
async def test_cancellation_mid_tool_prevents_action() -> None:
    store = MemoryStore()
    settings = Settings()
    session = await store.create_session(1, settings.session_secret)
    runner = AgentRunner(store, settings)
    runner.tools.latency_seconds = 0.08
    interaction = uuid4()
    task = asyncio.create_task(runner.run(session.id, interaction, "Refund invoice email: priya.pro@example.test pin: 333333"))
    await asyncio.sleep(0.02)
    store.cancelled.add(interaction)
    await task
    assert store.events[session.id][-1].payload["status"] == "cancelled"
    assert not store.actions


def test_session_summarization_preserves_verified_facts() -> None:
    store = MemoryStore()
    session = asyncio.run(store.create_session(1))
    session.facts["verified_identity"] = True
    session.messages = [{"role": "user", "content": f"message {index}"} for index in range(6)]
    store.summarize_if_needed(session.id, 2)
    assert len(session.messages) == 2 and session.summary
    assert session.facts["verified_identity"] is True
