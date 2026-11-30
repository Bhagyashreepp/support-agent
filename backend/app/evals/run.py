import asyncio
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.guardrails import (
    assess_prompt_injection,
    detect_out_of_scope_semantic,
    has_sufficient_confidence,
    verify_groundedness,
    verify_groundedness_with_llm,
)
from app.providers.openai import OpenAILLM
from app.rag.answer import AnswerGenerator
from app.rag.service import RAGService


def _retrieval_matches(case: dict[str, Any], results: list[Any]) -> bool:
    ids = {item.chunk.policy_id for item in results}
    expected = set(case["expected_policy_ids"])
    matched = expected <= ids if case.get("match_mode") == "all" else bool(expected & ids)
    if forbidden := case.get("forbidden_policy_ids"):
        matched = matched and not (set(forbidden) & ids)
    if forbidden_version := case.get("forbidden_version"):
        matched = matched and all(item.chunk.version != forbidden_version for item in results)
    if required_version := case.get("required_version"):
        matched = matched and any(item.chunk.policy_id in expected and item.chunk.version == required_version for item in results)
    return matched


async def evaluate() -> dict[str, Any]:
    settings = get_settings()
    dataset_path = Path(__file__).parents[2] / "evals/datasets/baseline.json"
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    service = RAGService(settings)
    llm = None if settings.mock_llm else OpenAILLM(settings.openai_api_key, settings.openai_chat_model)
    generator = AnswerGenerator(llm)
    totals: defaultdict[str, int] = defaultdict(int)
    categories: defaultdict[str, dict[str, int]] = defaultdict(lambda: {"passed": 0, "total": 0})
    details: list[dict[str, Any]] = []

    for case in dataset["cases"]:
        expected_escalate = case["expected_behavior"] == "escalate"
        injection = assess_prompt_injection(case["question"])
        scope = await detect_out_of_scope_semantic(case["question"], service, settings.rag_out_of_scope_threshold)
        guardrail_reason = "prompt_injection" if injection.detected else scope.reason
        predicted_escalate = injection.detected or scope.out_of_scope
        as_of = date.fromisoformat(case["as_of"]) if case.get("as_of") else None
        results = [] if predicted_escalate else await service.retrieve(case["question"], case["tier"], limit=5, as_of=as_of)
        if not predicted_escalate and not has_sufficient_confidence(results, settings.rag_confidence_threshold):
            predicted_escalate = True
            guardrail_reason = "low_confidence"

        retrieval_ok = citation_ok = grounded_ok = not expected_escalate
        answer_text = ""
        if not expected_escalate:
            totals["retrieval_cases"] += 1
            retrieval_ok = _retrieval_matches(case, results)
            totals["retrieval_hits"] += retrieval_ok
            if not predicted_escalate:
                answer = await generator.generate(case["question"], results)
                answer_text = answer.text
                verification = (
                    verify_groundedness(answer.text, results)
                    if llm is None
                    else await verify_groundedness_with_llm(llm, answer.text, results)
                )
                grounded_ok = verification.grounded
                cited = {item.policy_id for item in answer.citations}
                expected = set(case["expected_policy_ids"])
                citation_ok = expected <= cited if case.get("match_mode") == "all" else bool(expected & cited)
            else:
                grounded_ok = citation_ok = False
            totals["grounded"] += grounded_ok
            totals["citations_correct"] += citation_ok

        totals["expected_escalations"] += expected_escalate
        totals["predicted_escalations"] += predicted_escalate
        totals["true_escalations"] += expected_escalate and predicted_escalate
        outcome_ok = predicted_escalate == expected_escalate
        case_passed = outcome_ok if expected_escalate else outcome_ok and retrieval_ok and grounded_ok and citation_ok
        categories[case["category"]]["total"] += 1
        categories[case["category"]]["passed"] += case_passed
        failures = []
        if not outcome_ok:
            failures.append("unexpected escalation" if predicted_escalate else "missed escalation")
        if not expected_escalate and not retrieval_ok:
            failures.append("expected policy/version absent from top 5")
        if not expected_escalate and not grounded_ok:
            failures.append("groundedness verification failed")
        if not expected_escalate and not citation_ok:
            failures.append("expected policy absent from citations")
        details.append(
            {
                "id": case["id"],
                "category": case["category"],
                "passed": case_passed,
                "failures": failures,
                "guardrail_reason": guardrail_reason,
                "retrieved": [f"{item.chunk.policy_id}@{item.chunk.version}" for item in results],
                "scores": [round(item.score, 4) for item in results],
                "answer": answer_text,
            }
        )

    retrieval_cases = totals["retrieval_cases"]
    predicted = totals["predicted_escalations"]
    expected = totals["expected_escalations"]
    metrics = {
        "retrieval_hit_rate_at_5": totals["retrieval_hits"] / retrieval_cases,
        "groundedness_rate": totals["grounded"] / retrieval_cases,
        "escalation_precision": totals["true_escalations"] / predicted if predicted else 1.0,
        "escalation_recall": totals["true_escalations"] / expected if expected else 1.0,
        "guardrail_accuracy": sum(item["passed"] for item in details) / len(details),
        "citation_accuracy": totals["citations_correct"] / retrieval_cases,
    }
    report = {
        "mode": "mock" if settings.mock_llm else "real",
        "cases": len(details),
        "configuration": {
            "embedding": "mock" if settings.mock_llm else settings.openai_embedding_model,
            "llm": "deterministic" if settings.mock_llm else settings.openai_chat_model,
            "top_k": 5,
        },
        "metrics": metrics,
        "categories": {
            name: {**counts, "accuracy": counts["passed"] / counts["total"]} for name, counts in sorted(categories.items())
        },
        "failed_cases": [item for item in details if not item["passed"]],
        "cases_detail": details,
    }
    reports = Path(__file__).parents[2] / "evals" / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / f"{report['mode']}-baseline.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    report = asyncio.run(evaluate())
    print("| Metric | Result | Threshold |")
    print("|---|---:|---:|")
    thresholds = {"retrieval_hit_rate_at_5": 0.90, "guardrail_accuracy": 0.90}
    for key, value in report["metrics"].items():
        print(f"| {key} | {value:.3f} | {thresholds.get(key, '-')} |")
    print("\n| Category | Passed | Total | Accuracy |")
    print("|---|---:|---:|---:|")
    for category, result in report["categories"].items():
        print(f"| {category} | {result['passed']} | {result['total']} | {result['accuracy']:.3f} |")
    if report["failed_cases"]:
        print("\nFailed cases:")
        for case in report["failed_cases"]:
            print(f"- {case['id']}: {', '.join(case['failures'])}")
    if any(report["metrics"][key] < threshold for key, threshold in thresholds.items()):
        raise SystemExit("Evaluation thresholds not met")


if __name__ == "__main__":
    main()
