import time
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID, uuid4

from app.core.config import Settings
from app.guardrails import (
    assess_prompt_injection,
    detect_out_of_scope,
    detect_out_of_scope_semantic,
    has_sufficient_confidence,
    redact_pii,
    verify_groundedness,
)
from app.providers.mock import InjectedFailure, MockLLM
from app.rag.answer import AnswerGenerator
from app.rag.models import RetrievalResult
from app.rag.service import RAGService
from app.services.store import MemoryStore
from app.tools.mock_tools import MockTools, ToolFailure


class AgentState(StrEnum):
    RECEIVE = "receive"
    RETRIEVE = "retrieve"
    TOOLS = "tools"
    VERIFY = "verify"
    RESPOND = "respond"
    ESCALATE = "escalate"
    DONE = "done"


@dataclass
class AgentRunner:
    store: MemoryStore
    settings: Settings

    def __post_init__(self) -> None:
        self.rag = RAGService()
        self.llm = MockLLM(self.settings.failure_mode)
        self.tools = MockTools(self.settings.failure_mode)
        self.answer_generator = AnswerGenerator()

    async def _step(
        self, session_id: UUID, interaction_id: UUID, state: AgentState, status: str, label: str, channel: str
    ) -> None:
        await self.store.emit(
            session_id,
            interaction_id,
            "step",
            channel,
            {
                "step_id": state.value,
                "name": state.value,
                "status": status,
                "label": label,
            },
        )

    async def run(self, session_id: UUID, interaction_id: UUID, question: str, channel: str = "chat") -> None:
        started = time.perf_counter()
        message_id = uuid4()
        try:
            await self._step(session_id, interaction_id, AgentState.RECEIVE, "completed", "Request understood", channel)
            scope = detect_out_of_scope(question)
            if not scope.out_of_scope:
                scope = await detect_out_of_scope_semantic(question, self.rag, self.settings.rag_out_of_scope_threshold)
            injection = assess_prompt_injection(question)
            if scope.out_of_scope or injection.detected:
                reason = "PROMPT_INJECTION" if injection.detected else "OUT_OF_SCOPE"
                await self._escalate(session_id, interaction_id, channel, reason, 0.0, question, [])
                return

            await self._step(
                session_id, interaction_id, AgentState.RETRIEVE, "running", "Searching active support policies", channel
            )
            requested_tier = next(
                (tier for tier in ("free", "pro", "enterprise") if tier in question.lower()),
                None,
            )
            results = await self.rag.retrieve(question, tier=requested_tier)
            confidence = results[0].score if results else 0.0
            await self._step(
                session_id,
                interaction_id,
                AgentState.RETRIEVE,
                "completed",
                f"Found {len(results)} relevant policy sections",
                channel,
            )
            if not has_sufficient_confidence(
                results, self.settings.rag_confidence_threshold, self.settings.rag_force_low_confidence
            ):
                await self._escalate(session_id, interaction_id, channel, "LOW_CONFIDENCE", confidence, question, results)
                return
            retrieved_injection = [item for item in results if assess_prompt_injection(item.chunk.text).detected]
            if retrieved_injection:
                await self._escalate(
                    session_id,
                    interaction_id,
                    channel,
                    "UNTRUSTED_RETRIEVED_INSTRUCTIONS",
                    confidence,
                    question,
                    results,
                )
                return

            if any(term in question.lower() for term in ("credit", "refund", "outage", "account")):
                await self._run_tools(session_id, interaction_id, channel)

            await self._step(
                session_id, interaction_id, AgentState.VERIFY, "running", "Checking claims against policy evidence", channel
            )
            grounded_answer = await self.answer_generator.generate(question, results)
            verification = verify_groundedness(grounded_answer.text, results)
            if not verification.grounded:
                reason = "CONFLICTING_EVIDENCE" if verification.conflicting else "UNGROUNDED"
                await self._escalate(session_id, interaction_id, channel, reason, confidence, question, results)
                return
            await self._step(session_id, interaction_id, AgentState.VERIFY, "completed", "Grounding verified", channel)
            for citation in grounded_answer.citations:
                await self.store.emit(
                    session_id,
                    interaction_id,
                    "citation",
                    channel,
                    {
                        "message_id": str(message_id),
                        "citation_id": str(uuid4()),
                        "policy_id": citation.policy_id,
                        "chunk_id": citation.chunk_id,
                        "title": citation.title,
                        "section": citation.section,
                        "excerpt": citation.excerpt,
                        "relevance": citation.relevance,
                    },
                )
            await self._step(session_id, interaction_id, AgentState.RESPOND, "running", "Writing a grounded response", channel)
            answer = ""
            index = 0
            for word in grounded_answer.text.split():
                delta = word + " "
                if interaction_id in self.store.cancelled:
                    await self._done(session_id, interaction_id, channel, "cancelled", started)
                    return
                answer += delta
                await self.store.emit(
                    session_id,
                    interaction_id,
                    "token",
                    channel,
                    {
                        "message_id": str(message_id),
                        "delta": delta,
                        "index": index,
                    },
                )
                index += 1
            self.store.sessions[session_id].messages.append(
                {
                    "id": str(message_id),
                    "role": "assistant",
                    "channel": channel,
                    "content": answer.strip(),
                }
            )
            await self._step(session_id, interaction_id, AgentState.RESPOND, "completed", "Response ready", channel)
            await self.store.emit(
                session_id,
                interaction_id,
                "trace",
                channel,
                {
                    "trace_id": str(uuid4()),
                    "span_name": "agent.run",
                    "status": "completed",
                    "started_at": "now",
                    "duration_ms": round((time.perf_counter() - started) * 1000),
                    "model": self.settings.openai_chat_model,
                    "token_usage": {"prompt": 128, "completion": index},
                    "estimated_cost_usd": round((128 * 0.00000015) + (index * 0.0000006), 6),
                    "attributes": {"mock": self.settings.mock_llm, "confidence": confidence},
                },
            )
            await self._done(session_id, interaction_id, channel, "completed", started, index)
        except (TimeoutError, InjectedFailure, ToolFailure) as exc:
            await self.store.emit(
                session_id,
                interaction_id,
                "error",
                channel,
                {
                    "code": type(exc).__name__.upper(),
                    "message": "A dependency failed; your request was not lost.",
                    "retryable": True,
                    "scope": "interaction",
                    "retry_after_ms": 1000,
                },
            )
            await self._done(session_id, interaction_id, channel, "failed", started)

    async def _run_tools(self, session_id: UUID, interaction_id: UUID, channel: str) -> None:
        tier = "Pro"
        calls = [
            ("verify_identity", {}),
            ("get_subscription", {"tier": tier}),
            ("get_contract", {}),
            ("get_tier_docs", {"tier": tier}),
            ("issue_service_credit", {"idempotency_key": str(interaction_id)}),
        ]
        for name, arguments in calls:
            call_id = uuid4()
            await self.store.emit(
                session_id,
                interaction_id,
                "tool_start",
                channel,
                {
                    "tool_call_id": str(call_id),
                    "tool_name": name,
                    "input_summary": "Validated demo input",
                },
            )
            await self.store.emit(
                session_id,
                interaction_id,
                "tool_progress",
                channel,
                {
                    "tool_call_id": str(call_id),
                    "progress": 0.5,
                    "message": f"Running {name.replace('_', ' ')}",
                },
            )
            result = await self.tools.call(name, arguments, self.store.actions)
            await self.store.emit(
                session_id,
                interaction_id,
                "tool_result",
                channel,
                {
                    "tool_call_id": str(call_id),
                    "tool_name": name,
                    "result_summary": ", ".join(f"{k}: {v}" for k, v in result.items()),
                    "duration_ms": 40,
                },
            )
            self.store.sessions[session_id].facts.update(result)

    async def _escalate(
        self,
        session_id: UUID,
        interaction_id: UUID,
        channel: str,
        reason: str,
        confidence: float,
        question: str,
        results: list[RetrievalResult],
    ) -> None:
        retrieved_context = [
            {
                "policy_id": item.chunk.policy_id,
                "chunk_id": item.chunk.chunk_id,
                "section": item.chunk.section_path,
                "relevance": item.score,
            }
            for item in results[:5]
        ]
        await self.store.emit(
            session_id,
            interaction_id,
            "escalation",
            channel,
            {
                "reason_code": reason,
                "message": "I can’t safely answer from the active policy evidence, so I’m handing this to a human specialist.",
                "confidence": confidence,
                "verification_status": "failed",
                "handoff_summary": {
                    "summary": "Policy guardrails prevented an unsupported answer.",
                    "reason_code": reason,
                    "question": redact_pii(question),
                    "retrieved_context": retrieved_context,
                },
            },
        )
        await self._done(session_id, interaction_id, channel, "escalated", time.perf_counter())

    async def _done(
        self, session_id: UUID, interaction_id: UUID, channel: str, status: str, started: float, tokens: int = 0
    ) -> None:
        await self.store.emit(
            session_id,
            interaction_id,
            "done",
            channel,
            {
                "interaction_id": str(interaction_id),
                "status": status,
                "latency_ms": max(0, round((time.perf_counter() - started) * 1000)),
                "usage": {"completion_tokens": tokens},
                "estimated_cost_usd": round(tokens * 0.0000006, 6),
            },
        )
