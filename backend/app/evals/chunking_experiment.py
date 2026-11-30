import asyncio
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.rag.chunking import chunk_document
from app.rag.ingest import provider_for
from app.rag.parser import load_policies
from app.rag.service import RAGService


def _is_hit(case: dict[str, Any], ids: list[str]) -> bool:
    expected = set(case["expected_policy_ids"])
    found = set(ids)
    return expected <= found if case.get("match_mode") == "all" else bool(expected & found)


async def run() -> list[dict[str, Any]]:
    settings = get_settings()
    dataset = json.loads((Path(__file__).parents[2] / "evals/datasets/baseline.json").read_text())
    cases = [case for case in dataset["cases"] if case["expected_behavior"] == "answer"]
    provider = provider_for(settings)
    reports: list[dict[str, Any]] = []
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
        reciprocal_ranks = 0.0
        category_totals: defaultdict[str, int] = defaultdict(int)
        category_hits: defaultdict[str, int] = defaultdict(int)
        failed_cases = []
        for case in cases:
            as_of = date.fromisoformat(case["as_of"]) if case.get("as_of") else None
            results = await service.retrieve(case["question"], case["tier"], limit=5, as_of=as_of)
            ids = [item.chunk.policy_id for item in results]
            hit = _is_hit(case, ids)
            hits += hit
            category_totals[case["category"]] += 1
            category_hits[case["category"]] += hit
            first_rank = next(
                (index for index, policy_id in enumerate(ids, 1) if policy_id in case["expected_policy_ids"]),
                None,
            )
            reciprocal_ranks += 1 / first_rank if first_rank else 0
            if not hit:
                failed_cases.append({"id": case["id"], "retrieved": ids})
        reports.append(
            {
                "chunk_size": size,
                "overlap": overlap,
                "chunks": len(chunks),
                "average_chunk_tokens": sum(item.token_count for item in chunks) / len(chunks),
                "hit_rate_at_5": hits / len(cases),
                "mrr": reciprocal_ranks / len(cases),
                "categories": {name: category_hits[name] / total for name, total in sorted(category_totals.items())},
                "failed_cases": failed_cases,
            }
        )
    reports_path = Path(__file__).parents[2] / "evals/reports"
    reports_path.mkdir(parents=True, exist_ok=True)
    mode = "mock" if settings.mock_llm else "real"
    (reports_path / f"{mode}-chunking.json").write_text(json.dumps(reports, indent=2) + "\n")
    return reports


def main() -> None:
    print("| Size/overlap | Chunks | Avg tokens | Hit rate@5 | MRR |")
    print("|---|---:|---:|---:|---:|")
    for result in asyncio.run(run()):
        print(
            f"| {result['chunk_size']}/{result['overlap']} | {result['chunks']} | "
            f"{result['average_chunk_tokens']:.1f} | {result['hit_rate_at_5']:.3f} | {result['mrr']:.3f} |"
        )


if __name__ == "__main__":
    main()
