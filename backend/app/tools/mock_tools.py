import asyncio
import random
import re
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar
from uuid import uuid4

from pydantic import BaseModel

from app.data.customers import find_customer
from app.rag.service import RAGService, terms
from app.tools.models import (
    ContractOutput,
    CustomerInput,
    ExecuteActionInput,
    ExecuteActionOutput,
    FetchTierDocsInput,
    FetchTierDocsOutput,
    SubscriptionOutput,
    TierDocument,
    VerifyIdentityInput,
    VerifyIdentityOutput,
)


class ToolFailure(RuntimeError):
    pass


class RetryableToolFailure(ToolFailure):
    pass


T = TypeVar("T", bound=BaseModel)


class MockTools:
    """Typed deterministic adapters for simulated business systems."""

    destructive_actions = frozenset({"issue_refund", "cancel_subscription", "upgrade_plan", "service_credit"})

    def __init__(
        self,
        failure_mode: str = "",
        latency_seconds: float | None = 0.01,
        latency_ms_min: int = 0,
        latency_ms_max: int = 0,
        rag: RAGService | None = None,
    ) -> None:
        self.failure_mode = failure_mode
        self.latency_seconds = latency_seconds
        self.latency_ms_min = latency_ms_min
        self.latency_ms_max = latency_ms_max
        self._random = random.Random(42)
        self._attempts: dict[str, int] = {}
        self.rag = rag or RAGService()

    async def _run(self, name: str, operation: Callable[[], Awaitable[T]], retries: int = 2) -> T:
        for attempt in range(retries + 1):
            delay = (
                self.latency_seconds
                if self.latency_seconds is not None
                else self._random.uniform(self.latency_ms_min, self.latency_ms_max) / 1000
            )
            await asyncio.sleep(delay)
            self._attempts[name] = self._attempts.get(name, 0) + 1
            if self.failure_mode == f"tool_{name}":
                raise ToolFailure(f"Injected {name} failure")
            if self.failure_mode == f"tool_{name}_once" and self._attempts[name] == 1:
                if attempt < retries:
                    await asyncio.sleep(0.005 * (2**attempt))
                    continue
                raise RetryableToolFailure(f"Transient {name} failure")
            return await operation()
        raise RetryableToolFailure(f"Retries exhausted for {name}")

    async def verify_identity(self, value: VerifyIdentityInput) -> VerifyIdentityOutput:
        async def operation() -> VerifyIdentityOutput:
            customer = find_customer(value.email_or_customer_id)
            valid = bool(customer and customer.verification_token == value.verification_token)
            return VerifyIdentityOutput(verified=valid, customer_id=customer.customer_id if valid and customer else None)

        return await self._run("verify_identity", operation)

    async def get_subscription_tier(self, value: CustomerInput) -> SubscriptionOutput:
        async def operation() -> SubscriptionOutput:
            customer = find_customer(value.customer_id)
            if not customer:
                raise ToolFailure("Customer not found")
            return SubscriptionOutput(customer_id=customer.customer_id, tier=customer.tier)

        return await self._run("get_subscription_tier", operation)

    async def get_contract_status(self, value: CustomerInput) -> ContractOutput:
        async def operation() -> ContractOutput:
            customer = find_customer(value.customer_id)
            if not customer:
                raise ToolFailure("Customer not found")
            return ContractOutput(
                customer_id=customer.customer_id,
                status=customer.contract_status,
                renewal_date=customer.renewal_date,
                term=customer.term,
                seats=customer.seats,
                cancellation_window_days=customer.cancellation_window_days,
            )

        return await self._run("get_contract_status", operation)

    async def fetch_tier_docs(self, value: FetchTierDocsInput) -> FetchTierDocsOutput:
        async def operation() -> FetchTierDocsOutput:
            raw_terms = terms(value.topic)
            focused_topic = value.topic
            required_policy_id = value.policy_id
            for trigger, query, policy_id in (
                ("refund", "Refund Policy invoice eligibility", "refunds"),
                ("cancel", "Cancellation Policy monthly plans commitments", "cancellation"),
                ("upgrade", "Plan Change Policy upgrade eligibility", "plan-changes"),
                ("dispute", "Billing Disputes invoice dispute", "billing-disputes"),
                ("credit", "Service Credit Policy outage eligibility", "service-credits"),
            ):
                matches = trigger in raw_terms or (trigger == "cancel" and "cancellation" in raw_terms)
                if required_policy_id is None and matches:
                    focused_topic = query
                    required_policy_id = policy_id
                    break
            results = await self.rag.retrieve(focused_topic, tier=value.tier.value, policy_id=required_policy_id)
            topic_terms = terms(focused_topic) - {
                value.tier.value,
                "email",
                "pin",
                "token",
                "example",
                "test",
                "customer",
                "id",
                "last",
            }
            relevant = [
                item
                for item in results
                if item.score >= self.rag.settings.rag_confidence_threshold
                and len(item.chunk.text.strip()) >= 80
                and item.chunk.text.strip().casefold() != item.chunk.section_path.strip().casefold()
                and bool(topic_terms & terms(f"{item.chunk.title} {item.chunk.section_path} {item.chunk.text}"))
            ]
            return FetchTierDocsOutput(
                tier=value.tier,
                documents=[
                    TierDocument(
                        policy_id=item.chunk.policy_id,
                        chunk_id=item.chunk.chunk_id,
                        title=item.chunk.title,
                        section=item.chunk.section_path,
                        excerpt=self._excerpt(item.chunk.text, item.chunk.section_path),
                        score=item.score,
                    )
                    for item in relevant[:3]
                ],
            )

        return await self._run("fetch_tier_docs", operation)

    @staticmethod
    def _excerpt(text: str, section_path: str) -> str:
        for heading in section_path.split(" > "):
            text = re.sub(rf"^#{{1,6}}\s+{re.escape(heading)}(?:\s+|$)", "", text, flags=re.IGNORECASE)
        return text.strip()[:500]

    async def execute_action(self, value: ExecuteActionInput, actions: dict[str, dict[str, Any]]) -> ExecuteActionOutput:
        async def operation() -> ExecuteActionOutput:
            existing = actions.get(value.idempotency_key)
            if existing:
                return ExecuteActionOutput.model_validate({**existing, "idempotent_replay": True})
            status = "created" if value.action == "create_ticket" else "simulated"
            result = ExecuteActionOutput(
                action_id=f"act_{uuid4().hex[:12]}", action=value.action, status=status, details=value.params
            )
            actions[value.idempotency_key] = result.model_dump(mode="json")
            return result

        return await self._run("execute_action", operation)

    async def call(self, name: str, arguments: dict[str, Any], actions: dict[str, Any]) -> dict[str, Any]:
        dispatch: dict[str, Callable[[], Awaitable[BaseModel]]] = {
            "verify_identity": lambda: self.verify_identity(VerifyIdentityInput.model_validate(arguments)),
            "get_subscription_tier": lambda: self.get_subscription_tier(CustomerInput.model_validate(arguments)),
            "get_contract_status": lambda: self.get_contract_status(CustomerInput.model_validate(arguments)),
            "fetch_tier_docs": lambda: self.fetch_tier_docs(FetchTierDocsInput.model_validate(arguments)),
            "execute_action": lambda: self.execute_action(ExecuteActionInput.model_validate(arguments), actions),
        }
        if name not in dispatch:
            raise ToolFailure("Unknown tool")
        return (await dispatch[name]()).model_dump(mode="json")
