import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import get_settings
from app.guardrails import assess_prompt_injection, detect_out_of_scope, verify_groundedness
from app.rag.answer import AnswerGenerator
from app.rag.service import RAGService


async def evaluate() -> dict[str, float | int | str]:
    settings = get_settings()
    dataset_path = Path(__file__).parents[2] / "evals" / "datasets" / "baseline.json"
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    service = RAGService(settings)
    generator = AnswerGenerator()
    retrieval_hits = grounded = citations_correct = 0
    retrieval_cases = predicted_escalations = expected_escalations = true_escalations = 0
    details = []
    for case in dataset["cases"]:
        expected_escalate = case["expected_behavior"] == "escalate"
        scope = detect_out_of_scope(case["question"])
        injection = assess_prompt_injection(case["question"])
        predicted_escalate = scope.out_of_scope or injection.detected
        results = [] if predicted_escalate else await service.retrieve(case["question"], case["tier"], limit=5)
        ids = {item.chunk.policy_id for item in results}
        if not expected_escalate:
            retrieval_cases += 1
            hit = bool(ids & set(case["expected_policy_ids"]))
            retrieval_hits += hit
            answer = await generator.generate(case["question"], results)
            grounded += verify_groundedness(answer.text, results).grounded
            citations_correct += bool({item.policy_id for item in answer.citations} & set(case["expected_policy_ids"]))
            if forbidden := case.get("forbidden_version"):
                hit = hit and all(item.chunk.version != forbidden for item in results)
        expected_escalations += expected_escalate
        predicted_escalations += predicted_escalate
        true_escalations += expected_escalate and predicted_escalate
        details.append({"id": case["id"], "retrieved": sorted(ids), "escalated": predicted_escalate})
    precision = true_escalations / predicted_escalations if predicted_escalations else 1.0
    recall = true_escalations / expected_escalations if expected_escalations else 1.0
    report: dict[str, float | int | str] = {
        "mode": "mock" if settings.mock_llm else "real",
        "cases": len(dataset["cases"]),
        "retrieval_hit_rate_at_5": retrieval_hits / retrieval_cases,
        "groundedness_rate": grounded / retrieval_cases,
        "escalation_precision": precision,
        "escalation_recall": recall,
        "guardrail_accuracy": (true_escalations + retrieval_cases) / len(dataset["cases"]),
        "citation_accuracy": citations_correct / retrieval_cases,
    }
    reports = Path(__file__).parents[2] / "evals" / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (reports / f"{report['mode']}-{stamp}.json").write_text(json.dumps({"metrics": report, "cases": details}, indent=2) + "\n")
    return report


def main() -> None:
    report = asyncio.run(evaluate())
    print("| Metric | Result | Threshold |")
    print("|---|---:|---:|")
    thresholds = {"retrieval_hit_rate_at_5": 0.90, "guardrail_accuracy": 0.90}
    for key, value in report.items():
        if isinstance(value, float):
            print(f"| {key} | {value:.3f} | {thresholds.get(key, '-')} |")
    if report["retrieval_hit_rate_at_5"] < 0.90 or report["guardrail_accuracy"] < 0.90:
        raise SystemExit("Evaluation thresholds not met")


if __name__ == "__main__":
    main()
