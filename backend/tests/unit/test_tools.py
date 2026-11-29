import pytest

from app.tools.mock_tools import MockTools


@pytest.mark.asyncio
async def test_simulated_action_is_idempotent() -> None:
    actions = {}
    tools = MockTools()
    first = await tools.call("issue_service_credit", {"idempotency_key": "same"}, actions)
    second = await tools.call("issue_service_credit", {"idempotency_key": "same"}, actions)
    assert first == second
    assert len(actions) == 1

