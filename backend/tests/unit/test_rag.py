import json
from datetime import date

import pytest

from app.core.config import Settings
from app.providers.mock import MockEmbeddings
from app.rag.chunking import chunk_document, sections
from app.rag.ingest import build_index
from app.rag.parser import parse_policy
from app.rag.service import RAGService


@pytest.mark.asyncio
async def test_retrieval_prefers_matching_policy() -> None:
    results = await RAGService().retrieve("Pro service credit after an outage below 99.9 uptime", tier="Pro")
    assert results[0].chunk.policy_id == "service-credits"
    assert results[0].score >= 0.55


@pytest.mark.asyncio
async def test_retrieval_is_deterministic() -> None:
    service = RAGService()
    assert await service.retrieve("Enterprise outage") == await service.retrieve("Enterprise outage")


@pytest.mark.asyncio
async def test_tier_and_date_filters() -> None:
    service = RAGService()
    free = await service.retrieve("severity 1 support response", tier="free")
    assert all(item.chunk.tier in {"free", "all"} for item in free)
    current = await service.retrieve("14 day refund", tier="pro", as_of=date(2026, 5, 1))
    assert all(item.chunk.version != "1.0" for item in current if item.chunk.policy_id == "refunds")


def test_heading_aware_chunking_preserves_section_path() -> None:
    settings = Settings()
    document = parse_policy(settings.policy_source_dir / "refunds.md", settings.policy_source_dir.parent.parent)
    chunks = chunk_document(document, 20, 5)
    assert len(sections(document.body)) >= 3
    assert any("Eligibility" in item.section_path for item in chunks)
    assert all(item.token_count <= 20 for item in chunks)


class CountingEmbeddings(MockEmbeddings):
    calls = 0

    async def embed(self, texts):
        self.calls += len(texts)
        return await super().embed(texts)


@pytest.mark.asyncio
async def test_ingestion_is_idempotent_and_checksum_sensitive(tmp_path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    policy = source / "one.md"
    policy.write_text(
        "---\npolicy_id: one\ntitle: One\ntier: all\ncategory: test\nversion: 1.0\n"
        "effective_date: 2026-01-01\n---\n# One\n## Rule\nOriginal rule text."
    )
    settings = Settings(policy_source_dir=source, mock_index_path=tmp_path / "index.json")
    provider = CountingEmbeddings()
    first = await build_index(settings, provider)
    first_calls = provider.calls
    second = await build_index(settings, provider)
    assert first["embedded_documents"] == 1 and second["embedded_documents"] == 0
    assert provider.calls == first_calls
    policy.write_text(policy.read_text() + " Changed.")
    third = await build_index(settings, provider)
    assert third["embedded_documents"] == 1 and provider.calls > first_calls
    assert json.loads(settings.mock_index_path.read_text())["chunk_size"] == 500
