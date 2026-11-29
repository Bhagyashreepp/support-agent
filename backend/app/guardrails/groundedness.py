import re
from dataclasses import dataclass

from app.rag.models import RetrievalResult


@dataclass(frozen=True)
class GroundednessResult:
    grounded: bool
    coverage: float
    conflicting: bool


def verify_groundedness(answer: str, evidence: list[RetrievalResult], minimum_coverage: float = 0.55) -> GroundednessResult:
    if not answer or not evidence:
        return GroundednessResult(False, 0.0, False)
    evidence_terms = set(re.findall(r"[a-z0-9]+", " ".join(item.chunk.text.lower() for item in evidence)))
    claims = [part for part in re.split(r"(?<=[.!?])\s+", answer) if len(part.split()) >= 4]
    scores = []
    for claim in claims:
        claim_terms = set(re.findall(r"[a-z0-9]+", claim.lower())) - {"the", "a", "an", "and", "or", "to", "of", "is"}
        scores.append(len(claim_terms & evidence_terms) / max(len(claim_terms), 1))
    versions: dict[str, set[str]] = {}
    for item in evidence:
        versions.setdefault(item.chunk.policy_id, set()).add(item.chunk.version)
    conflicting = any(len(items) > 1 for items in versions.values())
    coverage = sum(scores) / len(scores) if scores else 0.0
    return GroundednessResult(coverage >= minimum_coverage and not conflicting, coverage, conflicting)
