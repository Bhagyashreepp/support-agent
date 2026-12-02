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

    action_patterns: tuple[tuple[ActionName, str], ...] = (
        ("issue_refund", r"refund\s+\w|(?:issue|give|process|request)\b.*\brefund\b|give me my money back\b"),
        ("cancel_subscription", r"cancel\s+\w"),
        ("upgrade_plan", r"upgrade\s+\w|change (?:my |the )?plan\b"),
        ("service_credit", r"(?:apply|issue|give|request|add|claim)\b.*\b(?:service |outage )?credits?\b"),
        ("create_ticket", r"(?:create|open|file|raise)\b.*\bticket\b|(?:connect|transfer|escalate)\b.*\b(?:human|specialist)\b"),
    )
    informational = re.compile(
        r"^(?:what|when|where|why|who|which|how|is|are|am|does|do|did|has|have|"
        r"explain|describe|tell me about|(?:can|could|would) you (?:explain|describe|tell me))\b"
    )
    account_reference = re.compile(
        r"\bmy (?:account|subscription|plan|contract|renewal|invoice|bill|charge|refund|"
        r"service credit|ticket|seat|data)\b|\bam i eligible\b|\bdo i qualify\b|"
        r"\b(?:can|could) i (?:get|claim|receive|cancel|upgrade|request)\b"
    )

    async def plan(self, question: str, facts: dict[str, Any]) -> AgentPlan:
        lower = question.lower().strip()
        request = re.sub(r"^(?:(?:can|could|would|will) you |i (?:want|need|would like) to |please )+", "", lower)
        action = None
        if not self.informational.match(lower):
            action = next((name for name, pattern in self.action_patterns if re.match(pattern, request)), None)
        account_specific = action is not None or bool(self.account_reference.search(lower))
        ambiguous = not account_specific and bool(
            re.fullmatch(r"(?:refunds?|cancell?ation|cancel|upgrade|(?:service )?credits?|ticket|outage)[\s?.!]*", lower)
        )
        intent = action or ("account_question" if account_specific else "clarify" if ambiguous else "policy_question")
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
        return AgentPlan(intent=intent, account_specific=account_specific, action=action, tool_calls=calls)
