from app.rag.models import RetrievalResult


def has_sufficient_confidence(results: list[RetrievalResult], threshold: float, forced_low: bool = False) -> bool:
    return not forced_low and bool(results) and results[0].score >= threshold
