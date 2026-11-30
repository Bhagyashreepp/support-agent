from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class LLMCall(BaseModel):
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: Decimal = Decimal("0")


class InteractionTrace(BaseModel):
    interaction_id: UUID
    channel: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    status: str = "running"
    system_prompt: str = ""
    messages: list[dict[str, str]] = Field(default_factory=list)
    retrieved_chunks: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    guardrails: dict[str, Any] = Field(default_factory=dict)
    final_answer: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
    llm_calls: list[LLMCall] = Field(default_factory=list)
    price_table: dict[str, str] = Field(default_factory=dict)

    def totals(self) -> dict[str, Any]:
        return {
            "input_tokens": sum(call.input_tokens for call in self.llm_calls),
            "output_tokens": sum(call.output_tokens for call in self.llm_calls),
            "estimated_cost_usd": sum((call.estimated_cost_usd for call in self.llm_calls), Decimal("0")).quantize(
                Decimal("0.00000001"), rounding=ROUND_HALF_UP
            ),
        }
