from dataclasses import dataclass

from app.tools.models import ActionName, ContractState, Tier


@dataclass(frozen=True)
class PermissionDecision:
    allowed: bool
    reason: str
    rule: str


def authorize_action(
    action: ActionName,
    tier: Tier,
    status: ContractState,
    *,
    charge_age_days: int | None = None,
    refund_window_days: int | None = None,
) -> PermissionDecision:
    if status == ContractState.IN_DISPUTE and action != "create_ticket":
        return PermissionDecision(False, "DISPUTED_ACCOUNT_BLOCKED", "Action blocked: account has an open billing dispute")
    if status in {ContractState.EXPIRED, ContractState.CANCELLED} and action != "create_ticket":
        return PermissionDecision(False, "CONTRACT_LIMITED", f"Action blocked: contract is {status.value}")
    if status == ContractState.TRIAL and action in {"issue_refund", "service_credit"}:
        return PermissionDecision(False, "TRIAL_NOT_BILLABLE", "Refund blocked: trial has no eligible paid charge")
    if tier == Tier.FREE and action in {"issue_refund", "service_credit"}:
        return PermissionDecision(False, "FREE_TIER_NOT_ELIGIBLE", "Refund blocked: Free tier is not eligible")
    if action == "issue_refund":
        if charge_age_days is None or refund_window_days is None:
            return PermissionDecision(False, "REFUND_WINDOW_UNKNOWN", "Refund needs review: charge date or window is missing")
        if charge_age_days > refund_window_days:
            return PermissionDecision(
                False,
                "REFUND_WINDOW_EXPIRED",
                f"Refund blocked: charge is {charge_age_days} days old; window is {refund_window_days} days",
            )
        return PermissionDecision(
            True,
            "ALLOWED",
            f"Refund allowed: {tier.value.title()}, {status.value.replace('_', ' ')} contract, "
            f"within {refund_window_days}-day window",
        )
    return PermissionDecision(True, "ALLOWED", f"{action.replace('_', ' ').title()} allowed for {tier.value.title()} tier")
