import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.tools.models import ActionName


class PlannedCall(BaseModel):
    name: Literal["verify_identity", "get_subscription_tier", "get_contract_status", "fetch_tier_docs", "execute_action"]
    arguments: dict[str, Any] = Field(default_factory=dict)


class AgentPlan(BaseModel):
    intent: str
    account_specific: bool
    action: ActionName | None = None
    tool_calls: list[PlannedCall]


class ScriptedPlanner:
    """Deterministic structured-output planner used when MOCK_LLM=true."""

    action_terms: tuple[tuple[ActionName, tuple[str, ...]], ...] = (
        ("issue_refund", ("refund", "money back")),
        ("cancel_subscription", ("cancel", "cancellation")),
        ("upgrade_plan", ("upgrade", "change plan")),
        ("service_credit", ("service credit", "credit", "outage")),
        ("create_ticket", ("ticket", "human", "specialist")),
    )

    async def plan(self, question: str, facts: dict[str, Any]) -> AgentPlan:
        lower = question.lower()
        action = next((name for name, terms in self.action_terms if any(term in lower for term in terms)), None)
        account_specific = action is not None or any(term in lower for term in ("my account", "my plan", "my contract"))
        calls: list[PlannedCall] = []
        if account_specific and not facts.get("verified_identity"):
            match = re.search(
                r"(?:email|customer(?: id)?)\s*[:=]\s*([^\s,]+).*?(?:pin|token)\s*[:=]\s*([A-Za-z0-9-]+)", question, re.I
            )
            if match:
                calls.append(
                    PlannedCall(
                        name="verify_identity",
                        arguments={"email_or_customer_id": match.group(1), "verification_token": match.group(2)},
                    )
                )
        return AgentPlan(intent=action or "policy_question", account_specific=account_specific, action=action, tool_calls=calls)
