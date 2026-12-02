import pytest

from app.evals.agent_routing import CASES, run_case


@pytest.mark.parametrize(("prompt", "intent", "status", "policy"), CASES)
async def test_agent_routing(prompt: str, intent: str | None, status: str, policy: str | None) -> None:
    await run_case(prompt, intent, status, policy)


async def test_ambiguous_request_asks_for_clarification() -> None:
    await run_case("Refund?", "clarify", "completed")
