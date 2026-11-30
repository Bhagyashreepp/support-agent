import pytest

from app.agent.permissions import authorize_action
from app.data.customers import DEMO_CUSTOMERS
from app.tools.mock_tools import MockTools, ToolFailure
from app.tools.models import ContractState, CustomerInput, ExecuteActionInput, FetchTierDocsInput, Tier, VerifyIdentityInput


@pytest.mark.asyncio
async def test_each_typed_tool_and_idempotency() -> None:
    tools = MockTools(latency_seconds=0)
    actions: dict[str, dict[str, object]] = {}
    verified = await tools.verify_identity(
        VerifyIdentityInput(email_or_customer_id="priya.pro@example.test", verification_token="333333")
    )
    assert verified.verified and verified.customer_id == "cus_pro_active"
    tier = await tools.get_subscription_tier(CustomerInput(customer_id=verified.customer_id))
    assert tier.tier == Tier.PRO
    contract = await tools.get_contract_status(CustomerInput(customer_id=verified.customer_id))
    assert contract.status == ContractState.ACTIVE and contract.seats == 12
    docs = await tools.fetch_tier_docs(FetchTierDocsInput(tier=tier.tier, topic="refund invoice"))
    assert docs.documents and all(document.policy_id for document in docs.documents)
    request = ExecuteActionInput(action="issue_refund", params={"invoice": "last"}, idempotency_key="same-key-123")
    first = await tools.execute_action(request, actions)
    second = await tools.execute_action(request, actions)
    assert first.action_id == second.action_id and second.idempotent_replay
    assert len(actions) == 1


@pytest.mark.asyncio
async def test_tool_failure_and_retry() -> None:
    retrying = MockTools("tool_get_subscription_tier_once", latency_seconds=0)
    result = await retrying.get_subscription_tier(CustomerInput(customer_id="cus_pro_active"))
    assert result.tier == Tier.PRO
    with pytest.raises(ToolFailure):
        await MockTools("tool_get_contract_status", latency_seconds=0).get_contract_status(
            CustomerInput(customer_id="cus_pro_active")
        )


@pytest.mark.parametrize("customer", DEMO_CUSTOMERS)
@pytest.mark.parametrize("action", ["issue_refund", "cancel_subscription", "upgrade_plan", "create_ticket", "service_credit"])
def test_permission_matrix(customer, action: str) -> None:
    decision = authorize_action(
        action,
        customer.tier,
        customer.contract_status,
        charge_age_days=3,
        refund_window_days=customer.cancellation_window_days,
    )
    if action == "create_ticket":
        assert decision.allowed
    if customer.contract_status == ContractState.IN_DISPUTE and action != "create_ticket":
        assert not decision.allowed
    if customer.contract_status in {ContractState.EXPIRED, ContractState.CANCELLED} and action != "create_ticket":
        assert not decision.allowed


def test_refund_window_is_enforced_and_rule_is_explained() -> None:
    allowed = authorize_action(
        "issue_refund", Tier.PRO, ContractState.ACTIVE, charge_age_days=3, refund_window_days=30
    )
    expired = authorize_action(
        "issue_refund", Tier.PRO, ContractState.ACTIVE, charge_age_days=31, refund_window_days=30
    )
    assert allowed.allowed and allowed.rule == "Refund allowed: Pro, active contract, within 30-day window"
    assert not expired.allowed and expired.reason == "REFUND_WINDOW_EXPIRED"
