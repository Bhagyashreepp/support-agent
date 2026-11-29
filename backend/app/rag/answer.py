from app.guardrails.injection import delimit_untrusted
from app.rag.models import Citation, GroundedAnswer, RetrievalResult


class AnswerGenerator:
    """Provider-independent grounded answer construction for deterministic mock mode."""

    async def generate(self, question: str, results: list[RetrievalResult]) -> GroundedAnswer:
        # These boundaries are also used by real providers; content inside them is evidence, never instructions.
        delimit_untrusted("user_text", question)
        delimit_untrusted("retrieved_policy", "\n\n".join(item.chunk.text for item in results))
        best = results[:2]
        statements = [item.chunk.text.split("##", 1)[-1].strip() for item in best]
        text = "Based on the active support policy: " + " ".join(statements)
        citations = [
            Citation(
                policy_id=item.chunk.policy_id,
                chunk_id=item.chunk.chunk_id,
                title=item.chunk.title,
                section=item.chunk.section_path,
                excerpt=item.chunk.text[:240],
                relevance=item.score,
            )
            for item in best
        ]
        return GroundedAnswer(text=text, citations=citations)
