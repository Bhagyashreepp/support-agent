from decimal import Decimal
from pathlib import Path

from app.guardrails.redaction import redact_pii
from app.observability.service import PriceTable


def test_redaction_removes_seeded_email_pin_and_tokens() -> None:
    value = redact_pii(
        {
            "message": "email priya.pro@example.test PIN: 333333 token abcdef-secret",
            "verification_token": "333333",
            "session_token": "signed.secret.value",
        }
    )
    serialized = str(value)
    assert "priya.pro@example.test" not in serialized
    assert "333333" not in serialized
    assert "abcdef-secret" not in serialized
    assert "signed.secret.value" not in serialized


def test_versioned_cost_calculation_is_an_estimate() -> None:
    table = PriceTable(Path(__file__).resolve().parents[3] / "deploy" / "prices.json")
    call = table.call("gpt-4o-mini", 1_000_000, 1_000_000)
    assert call.estimated_cost_usd == Decimal("0.75000000")
    assert table.label() == {"label": "estimate", "version": "2026-11-01", "date": "2026-11-01"}
