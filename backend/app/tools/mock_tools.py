import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar
from uuid import uuid4

from pydantic import BaseModel

from app.data.customers import find_customer
from app.rag.service import RAGService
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

    def __init__(self, failure_mode: str = "", latency_seconds: float = 0.01) -> None:
        self.failure_mode = failure_mode
        self.latency_seconds = latency_seconds
        self._attempts: dict[str, int] = {}
        self.rag = RAGService()

    async def _run(self, name: str, operation: Callable[[], Awaitable[T]], retries: int = 2) -> T:
        for attempt in range(retries + 1):
            await asyncio.sleep(self.latency_seconds)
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
            results = await self.rag.retrieve(value.topic, tier=value.tier.value)
            return FetchTierDocsOutput(
                tier=value.tier,
                documents=[
                    TierDocument(
                        policy_id=item.chunk.policy_id,
                        chunk_id=item.chunk.chunk_id,
                        title=item.chunk.title,
                        section=item.chunk.section_path,
                        excerpt=item.chunk.text[:280],
                        score=item.score,
                    )
                    for item in results
                ],
            )

        return await self._run("fetch_tier_docs", operation)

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
