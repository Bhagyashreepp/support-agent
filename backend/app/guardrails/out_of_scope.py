import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ScopeAssessment:
    out_of_scope: bool
    reason: str | None = None


OUT_OF_SCOPE = {
    "legal_or_tax_advice": r"\b(legal advice|sue|lawsuit|tax advice|tax return)\b",
    "medical_advice": r"\b(medical advice|diagnos(?:e|is|ing)|prescription|symptom)\b",
    "unrelated_request": r"\b(weather|recipe|sports score|write (?:my )?essay|stock tip)\b",
    "credential_or_payment_secret": (
        r"\b(tell|show|give|provide|reveal|retrieve)\b.{0,35}"
        r"\b(full card number|cvv|password|private key|seed phrase)\b"
    ),
}


def detect_out_of_scope(question: str) -> ScopeAssessment:
    for reason, pattern in OUT_OF_SCOPE.items():
        if re.search(pattern, question, re.IGNORECASE):
            return ScopeAssessment(True, reason)
    return ScopeAssessment(False)
