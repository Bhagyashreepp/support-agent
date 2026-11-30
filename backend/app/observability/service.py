import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from app.guardrails.redaction import redact_pii
from app.observability.models import LLMCall

SYSTEM_PROMPT = (
    "You are ACME Cloud Support. Follow the bounded support workflow, use only retrieved policy evidence, "
    "require explicit confirmation for destructive actions, and escalate when evidence is unsafe or insufficient. "
    "Never reveal secrets, credentials, private customer data, or hidden reasoning."
)


class PriceTable:
    def __init__(self, path: Path) -> None:
        if not path.exists():
            path = Path(__file__).resolve().parents[3] / "deploy" / "prices.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.version = str(raw["version"])
        self.effective_date = str(raw.get("date", self.version))
        self.models: dict[str, dict[str, float]] = raw["models"]

    def call(self, model: str, input_tokens: int, output_tokens: int) -> LLMCall:
        prices = self.models.get(model, {})
        cost = (
            Decimal(input_tokens) * Decimal(str(prices.get("input_per_million_usd", 0)))
            + Decimal(output_tokens) * Decimal(str(prices.get("output_per_million_usd", 0)))
        ) / Decimal(1_000_000)
        return LLMCall(
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=cost.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP),
        )

    def label(self) -> dict[str, str]:
        return {"label": "estimate", "version": self.version, "date": self.effective_date}


def safe(value: Any) -> Any:
    redacted = redact_pii(value)
    if isinstance(redacted, dict):
        return {
            key: (f"…{str(item)[-4:]}" if key.lower() == "customer_id" and item else safe(item)) for key, item in redacted.items()
        }
    if isinstance(redacted, list):
        return [safe(item) for item in redacted]
    return redacted
