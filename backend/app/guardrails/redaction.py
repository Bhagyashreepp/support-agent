import re
from typing import Any

PATTERNS = (
    (re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE), "[REDACTED_EMAIL]"),
    (re.compile(r"\b(?:\+?1[-. ]?)?\(?\d{3}\)?[-. ]?\d{3}[-. ]?\d{4}\b"), "[REDACTED_PHONE]"),
    (re.compile(r"\b(?:\d[ -]*?){13,19}\b"), "[REDACTED_PAYMENT_CARD]"),
    (re.compile(r"(?i)\b(password|api[_ -]?key|verification token)\s*[:=]\s*\S+"), r"\1=[REDACTED_SECRET]"),
    (re.compile(r"(?i)\b(pin|token|session[_ -]?token|bearer)\s*[:=]?\s+[A-Za-z0-9._~+/=-]{4,}"), r"\1=[REDACTED_SECRET]"),
)

SENSITIVE_KEYS = {"pin", "token", "session_token", "verification_token", "password", "api_key", "authorization"}


def redact_pii(value: Any) -> Any:
    if isinstance(value, str):
        for pattern, replacement in PATTERNS:
            value = pattern.sub(replacement, value)
        return value
    if isinstance(value, dict):
        return {key: "[REDACTED_SECRET]" if key.lower() in SENSITIVE_KEYS else redact_pii(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_pii(item) for item in value]
    return value
