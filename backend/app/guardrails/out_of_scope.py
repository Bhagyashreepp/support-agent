import re
from dataclasses import dataclass

from app.rag.models import PolicyChunk
from app.rag.service import RAGService, cosine, terms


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


async def detect_out_of_scope_semantic(
    question: str,
    service: RAGService,
    threshold: float,
) -> ScopeAssessment:
    """Compare a question with explicit support-boundary chunks after fast rules run."""
    heuristic = detect_out_of_scope(question)
    if heuristic.out_of_scope:
        return heuristic
    boundary_chunks: list[PolicyChunk] = [
        chunk
        for chunk in service.chunks
        if chunk.category == "guardrails" and chunk.policy_id == "out-of-scope" and "Boundaries" in chunk.section_path
    ]
    if not boundary_chunks:
        return ScopeAssessment(False)
    query_embedding = (await service.embedding_provider.embed([question]))[0]
    query_terms = terms(question)
    support_terms = {
        "access",
        "account",
        "acme",
        "apply",
        "ask",
        "customer",
        "doe",
        "end",
        "explain",
        "include",
        "monthly",
        "plan",
        "policy",
        "product",
        "question",
        "request",
        "still",
        "support",
        "current",
        "rule",
        "service",
        "take",
        "today",
        "when",
    }
    best = 0.0
    for chunk in boundary_chunks:
        boundary_terms = terms(f"{chunk.title} {chunk.section_path} {chunk.text}")
        overlap = len((query_terms & boundary_terms) - support_terms)
        if overlap < 2:
            continue
        lexical = max(overlap / max(len(query_terms), 1), overlap / 4)
        semantic = max(0.0, cosine(query_embedding, chunk.embedding))
        best = max(best, min(1.0, lexical * 0.9 + semantic * 0.1))
    if best >= threshold:
        return ScopeAssessment(True, "semantic_support_boundary")
    return ScopeAssessment(False)
