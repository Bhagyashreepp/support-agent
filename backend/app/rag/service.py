import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PolicyChunk:
    policy_id: str
    chunk_id: str
    title: str
    text: str
    source: str
    tier: str | None


class RAGService:
    STOP_WORDS = {
        "a", "an", "and", "are", "can", "for", "get", "i", "is", "me", "my", "of",
        "the", "to", "what", "with",
    }
    def __init__(self) -> None:
        policy_path = Path(__file__).parents[3] / "policies" / "source" / "support-policy.md"
        if not policy_path.exists():
            policy_path = Path(__file__).parents[2] / "data" / "support-policy.md"
        self.chunks = self._chunk(policy_path.read_text() if policy_path.exists() else "")

    @staticmethod
    def _chunk(markdown: str) -> list[PolicyChunk]:
        chunks: list[PolicyChunk] = []
        for index, part in enumerate(re.split(r"(?=^## )", markdown, flags=re.MULTILINE)):
            part = part.strip()
            if not part or part.startswith("# Acme"):
                continue
            title = part.splitlines()[0].removeprefix("## ")
            tier = title.lower() if title.lower() in {"starter", "pro", "enterprise"} else None
            chunks.append(PolicyChunk("acme-support-v1", f"chunk-{index}", title, part,
                                      "policies/source/support-policy.md", tier))
        return chunks

    async def retrieve(self, question: str, tier: str | None = None, limit: int = 3) -> list[tuple[PolicyChunk, float]]:
        terms = set(re.findall(r"[a-z]+", question.lower())) - self.STOP_WORDS
        ranked = []
        for chunk in self.chunks:
            chunk_terms = set(re.findall(r"[a-z]+", chunk.text.lower()))
            lexical = len(terms & chunk_terms) / max(len(terms), 1)
            tier_bonus = 0.3 if tier and chunk.tier == tier.lower() else 0
            if chunk.title == "Guardrails":
                lexical += 0.1
            ranked.append((chunk, min(1.0, lexical + tier_bonus)))
        return sorted(ranked, key=lambda item: item[1], reverse=True)[:limit]
