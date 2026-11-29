import pytest

from app.rag.service import RAGService


@pytest.mark.asyncio
async def test_retrieval_prefers_matching_policy() -> None:
    results = await RAGService().retrieve("Pro service credit after a two hour outage", tier="Pro")
    assert results[0][0].title == "Pro"
    assert results[0][1] >= 0.55


@pytest.mark.asyncio
async def test_retrieval_is_deterministic() -> None:
    service = RAGService()
    assert await service.retrieve("Enterprise outage") == await service.retrieve("Enterprise outage")

