from dataclasses import dataclass

from app.tools.models import ActionName, ContractState, Tier


@dataclass(frozen=True)
class PermissionDecision:
    allowed: bool
    reason: str


def authorize_action(action: ActionName, tier: Tier, status: ContractState) -> PermissionDecision:
    if status == ContractState.IN_DISPUTE and action != "create_ticket":
        return PermissionDecision(False, "DISPUTED_ACCOUNT_BLOCKED")
    if status in {ContractState.EXPIRED, ContractState.CANCELLED} and action != "create_ticket":
        return PermissionDecision(False, "CONTRACT_LIMITED")
    if status == ContractState.TRIAL and action in {"issue_refund", "service_credit"}:
        return PermissionDecision(False, "TRIAL_NOT_BILLABLE")
    if tier == Tier.FREE and action in {"issue_refund", "service_credit"}:
        return PermissionDecision(False, "FREE_TIER_NOT_ELIGIBLE")
    return PermissionDecision(True, "ALLOWED")
