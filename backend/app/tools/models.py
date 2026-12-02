from datetime import date
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class Tier(StrEnum):
    FREE = "free"
    PRO = "pro"
    ENTERPRISE = "enterprise"


class ContractState(StrEnum):
    ACTIVE = "active"
    EXPIRING_SOON = "expiring_soon"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    IN_DISPUTE = "in_dispute"
    TRIAL = "trial"


class VerifyIdentityInput(BaseModel):
    email_or_customer_id: str = Field(min_length=3, max_length=254)
    verification_token: str = Field(min_length=4, max_length=32)


class VerifyIdentityOutput(BaseModel):
    verified: bool
    customer_id: str | None = None


class CustomerInput(BaseModel):
    customer_id: str


class SubscriptionOutput(BaseModel):
    customer_id: str
    tier: Tier


class ContractOutput(BaseModel):
    customer_id: str
    status: ContractState
    renewal_date: date
    term: Literal["monthly", "annual"]
    seats: int = Field(ge=1)
    cancellation_window_days: int = Field(ge=0)


class FetchTierDocsInput(BaseModel):
    tier: Tier
    topic: str = Field(min_length=1, max_length=500)
    policy_id: str | None = None


class TierDocument(BaseModel):
    policy_id: str
    chunk_id: str
    title: str
    section: str
    excerpt: str
    score: float


class FetchTierDocsOutput(BaseModel):
    tier: Tier
    documents: list[TierDocument]


ActionName = Literal["issue_refund", "cancel_subscription", "upgrade_plan", "create_ticket", "service_credit"]


class ExecuteActionInput(BaseModel):
    action: ActionName
    params: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=8, max_length=200)


class ExecuteActionOutput(BaseModel):
    action_id: str
    action: ActionName
    status: Literal["simulated", "created"]
    idempotent_replay: bool = False
    details: dict[str, Any] = Field(default_factory=dict)
