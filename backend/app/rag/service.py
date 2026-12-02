import json
import math
import re
from collections import Counter
from datetime import date
from pathlib import Path

from app.core.config import Settings, get_settings
from app.providers.interfaces import EmbeddingProvider
from app.providers.mock import MockEmbeddings
from app.providers.openai import OpenAIEmbeddings
from app.rag.models import PolicyChunk, RetrievalResult
from app.resilience import ResilientCall

STOP_WORDS = {
    "a",
    "an",
    "and",
    "are",
    "can",
    "do",
    "for",
    "get",
    "how",
    "i",
    "in",
    "is",
    "me",
    "my",
    "of",
    "on",
    "the",
    "to",
    "what",
    "with",
}


def terms(text: str) -> set[str]:
    raw = set(re.findall(r"[a-z0-9]+", text.lower())) - STOP_WORDS
    normalized = {token[:-1] if len(token) > 3 and token.endswith("s") else token for token in raw}
    synonyms = {
        "debit": "charge",
        "unwound": "refund",
        "unwind": "refund",
        "portable": "export",
        "copy": "export",
        "record": "data",
        "stop": "cancel",
        "recurring": "subscription",
        "arrangement": "plan",
        "joining": "first",
        "joined": "first",
    }
    return {synonyms.get(token, token) for token in normalized}


def cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    denominator = math.sqrt(sum(x * x for x in left)) * math.sqrt(sum(x * x for x in right))
    return sum(x * y for x, y in zip(left, right, strict=True)) / denominator if denominator else 0.0


class RAGService:
    def __init__(
        self,
        settings: Settings | None = None,
        embedding_provider: EmbeddingProvider | None = None,
        chunks: list[PolicyChunk] | None = None,
        embedding_resilience: ResilientCall[list[list[float]]] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.embedding_provider = embedding_provider or (
            MockEmbeddings(self.settings.failure_mode)
            if self.settings.mock_llm
            else OpenAIEmbeddings(self.settings.openai_api_key, self.settings.openai_embedding_model)
        )
        self.chunks = chunks if chunks is not None else self._load_index(self.settings.mock_index_path)
        self.embedding_resilience = embedding_resilience

    @staticmethod
    def _load_index(path: Path) -> list[PolicyChunk]:
        if not path.exists():
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
        return [PolicyChunk.model_validate(item) for item in data.get("chunks", [])]

    async def retrieve(
        self, question: str, tier: str | None = None, limit: int | None = None, as_of: date | None = None,
        *, policy_id: str | None = None,
    ) -> list[RetrievalResult]:
        as_of = as_of or date.today()
        async def embed() -> list[list[float]]:
            return await self.embedding_provider.embed([question])

        embeddings = (
            await self.embedding_resilience.run(embed)
            if self.embedding_resilience is not None
            else await embed()
        )
        query_embedding = embeddings[0]
        query_terms = terms(question)
        chunk_term_sets = [terms(f"{chunk.title} {chunk.section_path} {chunk.text}") for chunk in self.chunks]
        frequencies = Counter(term for chunk_terms in chunk_term_sets for term in chunk_terms)
        query_weight = sum(math.log((len(self.chunks) + 1) / (frequencies[term] + 1)) + 1 for term in query_terms)
        ranked: list[RetrievalResult] = []
        for chunk, chunk_terms in zip(self.chunks, chunk_term_sets, strict=True):
            if policy_id and chunk.policy_id != policy_id:
                continue
            if tier and chunk.tier not in {tier.lower(), "all"}:
                continue
            if chunk.effective_date > as_of or (chunk.expires_date and chunk.expires_date < as_of):
                continue
            matched = query_terms & chunk_terms
            weighted_overlap = sum(math.log((len(self.chunks) + 1) / (frequencies[term] + 1)) + 1 for term in matched)
            lexical = max(weighted_overlap / max(query_weight, 1), len(matched) / 4)
            semantic = max(0.0, cosine(query_embedding, chunk.embedding))
            score = min(1.0, lexical * 0.9 + semantic * 0.1)
            if terms(chunk.title) & query_terms:
                score = min(1.0, score + 0.12)
            if any(
                marker in chunk.section_path
                for marker in ("Scope, authority, and evidence", "Source precedence", "Decision procedure")
            ):
                score *= 0.2
            if tier and chunk.tier == tier.lower():
                score = min(1.0, score + 0.20)
            ranked.append(RetrievalResult(chunk=chunk, score=score))
        ranked.sort(key=lambda result: (result.score, result.chunk.effective_date), reverse=True)
        selected = ranked[: (limit or self.settings.rag_top_k)]
        return self._rerank(question, selected) if self.settings.rag_reranker_enabled else selected

    @staticmethod
    def _rerank(question: str, results: list[RetrievalResult]) -> list[RetrievalResult]:
        intent_terms = terms(question)
        return sorted(results, key=lambda item: (len(intent_terms & terms(item.chunk.section_path)), item.score), reverse=True)
