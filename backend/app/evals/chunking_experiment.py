import asyncio
import json
from pathlib import Path

from app.core.config import get_settings
from app.providers.mock import MockEmbeddings
from app.rag.chunking import chunk_document
from app.rag.parser import load_policies
from app.rag.service import RAGService


async def run() -> list[dict[str, float | int]]:
    settings = get_settings()
    dataset = json.loads((Path(__file__).parents[2] / "evals/datasets/baseline.json").read_text())
    cases = [case for case in dataset["cases"] if case["expected_behavior"] == "answer"]
    provider = MockEmbeddings()
    reports = []
    for size, overlap in ((300, 50), (500, 100), (800, 150)):
        chunks = []
        for document in load_policies(settings.policy_source_dir):
            fresh = chunk_document(document, size, overlap)
            vectors = await provider.embed([item.text for item in fresh])
            for chunk, vector in zip(fresh, vectors, strict=True):
                chunk.embedding = vector
            chunks.extend(fresh)
        service = RAGService(settings, provider, chunks)
        hits = 0
        for case in cases:
            results = await service.retrieve(case["question"], case["tier"], limit=5)
            hits += bool({item.chunk.policy_id for item in results} & set(case["expected_policy_ids"]))
        reports.append({"chunk_size": size, "overlap": overlap, "chunks": len(chunks), "hit_rate_at_5": hits / len(cases)})
    return reports


def main() -> None:
    for result in asyncio.run(run()):
        print(json.dumps(result))


if __name__ == "__main__":
    main()
