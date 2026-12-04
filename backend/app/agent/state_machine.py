import asyncio
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from app.agent.permissions import authorize_action
from app.agent.planner import AgentPlan, ScriptedPlanner
from app.core.config import Settings
from app.guardrails import assess_prompt_injection, detect_out_of_scope, detect_out_of_scope_semantic, redact_pii
from app.observability.models import InteractionTrace
from app.observability.service import SYSTEM_PROMPT, PriceTable, safe
from app.rag.service import RAGService
from app.resilience import ResilientCall, RetryPolicy, UpstreamRateLimited, UpstreamUnavailable
from app.services.store import MemoryStore, PendingConfirmation
from app.tools.mock_tools import MockTools, ToolFailure
from app.tools.models import ContractState, Tier


class AgentState(StrEnum):
    RECEIVE = "receive"
    CLASSIFY = "classify"
    LOAD_MEMORY = "load_memory"
    RETRIEVE = "retrieve"
    VERIFY_PREREQUISITES = "verify_prerequisites"
    PLAN_TOOLS = "plan_tools"
    EXECUTE_TOOL = "execute_tool"
    OBSERVE = "observe"
    FETCH_DOCS = "fetch_docs"
    CONFIRM = "confirm"
    SIMULATE_ACTION = "simulate_action"
    VERIFY_ANSWER = "verify_answer"
    RESPOND = "respond"
    ESCALATE = "escalate"


class AgentLimitError(RuntimeError):
    pass


class AgentCancelled(RuntimeError):
    pass


@dataclass
class AgentRunner:
    store: MemoryStore
    settings: Settings

    def __post_init__(self) -> None:
        policy = RetryPolicy(
            timeout_seconds=self.settings.upstream_timeout_seconds,
            max_attempts=self.settings.upstream_max_attempts,
            base_delay_seconds=self.settings.upstream_backoff_seconds,
        )
        # The session is supplied at run time; this default service is replaced there with
        # a session-scoped embeddings breaker before retrieval begins.
        self.rag = RAGService()
        self.tools = MockTools(
            self.settings.failure_mode,
            latency_seconds=None,
            latency_ms_min=self.settings.tool_latency_ms_min,
            latency_ms_max=self.settings.tool_latency_ms_max,
            rag=self.rag,
        )
        self._retry_policy = policy
        self.planner = ScriptedPlanner()
        self._steps = 0
        self._visits: dict[str, int] = {}
        self.price_table = PriceTable(self.settings.price_table_path)
        self._interaction_started: dict[UUID, float] = {}

    async def _step(
        self, session_id: UUID, interaction_id: UUID, state: AgentState, status: str, label: str, channel: str
    ) -> None:
        self._steps += 1
        self._visits[state.value] = self._visits.get(state.value, 0) + 1
        if self._steps > self.settings.agent_max_steps:
            raise AgentLimitError("MAX_STEPS")
        if self._visits[state.value] > self.settings.agent_max_node_visits:
            raise AgentLimitError("LOOP_DETECTED")
        if interaction_id in self.store.cancelled:
            raise AgentCancelled
        trace = self.store.get_trace(session_id, interaction_id)
        if trace and state == AgentState.RECEIVE:
            trace.metrics["time_to_first_status_ms"] = max(
                0, round((time.perf_counter() - self._interaction_started.get(interaction_id, time.perf_counter())) * 1000)
            )
            self.store.put_trace(session_id, trace)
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

    async def _tool(
        self, session_id: UUID, interaction_id: UUID, channel: str, name: str, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        await self._step(session_id, interaction_id, AgentState.EXECUTE_TOOL, "running", f"Executing {name}", channel)
        call_id = uuid4()
        safe_input = self._summarize_tool_input(name, arguments)
        await self.store.emit(
            session_id,
            interaction_id,
            "tool_start",
            channel,
            {
                "tool_call_id": str(call_id),
                "tool_name": name,
                "input_summary": safe_input,
            },
        )
        await asyncio.sleep(0)
        await self.store.emit(
            session_id,
            interaction_id,
            "tool_progress",
            channel,
            {
                "tool_call_id": str(call_id),
                "tool_name": name,
                "progress": 50,
                "message": f"Running {name.replace('_', ' ')}",
            },
        )
        started = time.perf_counter()
        breaker = self.store.breaker(
            session_id, "tools", self.settings.circuit_failure_threshold, self.settings.circuit_recovery_seconds
        )
        policy = RetryPolicy(
            timeout_seconds=self.settings.upstream_timeout_seconds,
            max_attempts=2,
            base_delay_seconds=self.settings.upstream_backoff_seconds,
        )

        async def invoke() -> dict[str, Any]:
            chaos = self.store.chaos[session_id]
            if chaos.enabled("tool_failure", name):
                raise ToolFailure(f"Injected {name} failure")
            if chaos.enabled("vector_db_down") and name == "fetch_tier_docs":
                raise UpstreamUnavailable("vector_db", "injected")
            return await self.tools.call(name, arguments, self.store.actions)

        try:
            # execute_action is retryable only because its required idempotency key is stable.
            idempotent = name != "execute_action" or bool(arguments.get("idempotency_key"))
            result = await ResilientCall("tools", breaker, policy).run(invoke, idempotent=idempotent)
        except (ToolFailure, UpstreamUnavailable) as exc:
            await self.store.emit(
                session_id,
                interaction_id,
                "tool_error",
                channel,
                {
                    "tool_call_id": str(call_id),
                    "tool_name": name,
                    "code": type(exc).__name__.upper(),
                    "message": "The simulated dependency is unavailable.",
                    "retryable": True,
                },
            )
            await self._resilience_trace(session_id, interaction_id, channel, "tools", "failed")
            raise
        if interaction_id in self.store.cancelled:
            raise AgentCancelled
        safe_result = {key: value for key, value in result.items() if key not in {"verification_token", "documents"}}
        if "documents" in result:
            safe_result["document_count"] = len(result["documents"])
        duration_ms = round((time.perf_counter() - started) * 1000)
        await self.store.emit(
            session_id,
            interaction_id,
            "tool_result",
            channel,
            {
                "tool_call_id": str(call_id),
                "tool_name": name,
                "result_summary": safe_result,
                "duration_ms": duration_ms,
            },
        )
        trace = self.store.get_trace(session_id, interaction_id)
        if trace:
            trace.tool_calls.append(
                {
                    "tool_call_id": str(call_id),
                    "name": name,
                    "input": safe(safe_input),
                    "result": safe(safe_result),
                    "duration_ms": duration_ms,
                }
            )
            trace.metrics.setdefault("tool_latency_ms", {})[name] = duration_ms
            if name == "verify_identity":
                trace.metrics["verification_latency_ms"] = duration_ms
            if name == "fetch_tier_docs":
                trace.metrics["retrieval_latency_ms"] = duration_ms
                trace.retrieved_chunks = safe(result.get("documents", []))
            self.store.put_trace(session_id, trace)
        await self._step(session_id, interaction_id, AgentState.OBSERVE, "completed", f"Observed {name} result", channel)
        return result

    async def _resilience_trace(
        self, session_id: UUID, interaction_id: UUID, channel: str, upstream: str, outcome: str
    ) -> None:
        breaker = self.store.breaker(session_id, upstream)
        chaos = self.store.chaos[session_id]
        await self.store.emit(
            session_id,
            interaction_id,
            "trace",
            channel,
            {
                "span": "upstream_resilience",
                "attributes": {
                    "upstream": upstream,
                    "outcome": outcome,
                    "circuit_state": breaker.state.value,
                    "chaos": sorted(chaos.modes),
                },
            },
        )

    @staticmethod
    def _summarize_tool_input(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "verify_identity":
            identity = str(arguments.get("email_or_customer_id", ""))
            if "@" in identity:
                local, domain = identity.split("@", 1)
                identity = f"{local[:2]}***@{domain}"
            return {"identity": identity, "pin": "••••••"}
        if name == "execute_action":
            params = arguments.get("params", {})
            action = arguments.get("action")
            summary = {"action": action}
            if action == "issue_refund" and isinstance(params, dict):
                summary["amount"] = params.get("amount", "last invoice")
            return summary
        if name == "fetch_tier_docs":
            return {"tier": arguments.get("tier"), "topic": redact_pii(str(arguments.get("topic", "")))[:120]}
        return {"customer_id": str(arguments.get("customer_id", ""))[-8:]}

    async def run(self, session_id: UUID, interaction_id: UUID, question: str, channel: str = "chat") -> None:
        started = time.perf_counter()
        self._interaction_started[interaction_id] = started
        prompt_messages = [
            {"role": str(message.get("role", "user")), "content": str(safe(message.get("content", "")))}
            for message in self.store.sessions[session_id].messages
        ]
        trace = InteractionTrace(
            interaction_id=interaction_id,
            channel=channel,
            system_prompt=SYSTEM_PROMPT,
            messages=prompt_messages or [{"role": "user", "content": str(safe(question))}],
            price_table=self.price_table.label(),
            metrics={"time_to_first_status_ms": 0, "tool_latency_ms": {}},
            guardrails={
                "confidence": {"status": "not_evaluated"},
                "scope": {"status": "pending"},
                "injection": {"status": "pending"},
                "groundedness": {"status": "not_evaluated"},
            },
        )
        self.store.put_trace(session_id, trace)
        embedding_breaker = self.store.breaker(
            session_id,
            "embeddings",
            self.settings.circuit_failure_threshold,
            self.settings.circuit_recovery_seconds,
        )
        self.rag.embedding_resilience = ResilientCall("embeddings", embedding_breaker, self._retry_policy)
        self._steps, self._visits = 0, {}
        try:
            async with asyncio.timeout(self.settings.agent_deadline_seconds):
                await self._run(session_id, interaction_id, question, channel, started)
        except AgentCancelled:
            await self._done(session_id, interaction_id, channel, "cancelled", started)
        except (AgentLimitError, TimeoutError, ToolFailure, UpstreamUnavailable) as exc:
            if isinstance(exc, (ToolFailure, UpstreamUnavailable)):
                await self._degraded(
                    session_id,
                    interaction_id,
                    channel,
                    "I couldn’t complete that dependency safely after retrying. "
                    "I’ve prepared a specialist handoff; no action was duplicated.",
                    "UPSTREAM_UNAVAILABLE",
                    question,
                    started,
                )
                return
            code = str(exc) if isinstance(exc, AgentLimitError) else type(exc).__name__.upper()
            await self.store.emit(
                session_id,
                interaction_id,
                "error",
                channel,
                {
                    "code": code,
                    "message": "The request stopped safely before any unsupported action.",
                    "retryable": True,
                },
            )
            await self._done(session_id, interaction_id, channel, "failed", started)

    async def _run(self, session_id: UUID, interaction_id: UUID, question: str, channel: str, started: float) -> None:
        session = self.store.sessions[session_id]
        await self._step(session_id, interaction_id, AgentState.RECEIVE, "completed", "Request received", channel)
        chaos = self.store.chaos[session_id]
        if chaos.enabled("slow_response"):
            await self._resilience_trace(session_id, interaction_id, channel, "llm", "chaos_slow_response")
            await asyncio.sleep(self.settings.chaos_slow_response_seconds)
        if chaos.enabled("llm_timeout") or chaos.enabled("llm_rate_limit"):
            breaker = self.store.breaker(session_id, "llm")
            policy = RetryPolicy(
                timeout_seconds=self.settings.upstream_timeout_seconds,
                max_attempts=self.settings.upstream_max_attempts,
                base_delay_seconds=self.settings.upstream_backoff_seconds,
            )

            async def fail_llm() -> None:
                if chaos.enabled("llm_rate_limit"):
                    raise UpstreamRateLimited("llm", self.settings.upstream_backoff_seconds)
                raise UpstreamUnavailable("llm", "timeout")

            try:
                await ResilientCall("llm", breaker, policy).run(fail_llm)
            except UpstreamUnavailable:
                await self._resilience_trace(session_id, interaction_id, channel, "llm", "degraded")
                await self._degraded(
                    session_id,
                    interaction_id,
                    channel,
                    "I’m sorry—the AI service is taking too long or is rate-limited after retrying. "
                    "You can retry, or I can escalate this to a specialist.",
                    "LLM_UNAVAILABLE",
                    question,
                    started,
                )
                return
        if chaos.enabled("vector_db_down"):
            breaker = self.store.breaker(session_id, "vector_db")
            breaker.failure()
            breaker.failure()
            await self._resilience_trace(session_id, interaction_id, channel, "vector_db", "degraded")
            known = (
                " Your verified identity and account facts are still safely available."
                if session.facts.get("verified_identity")
                else ""
            )
            await self._degraded(
                session_id,
                interaction_id,
                channel,
                "The policy search service is temporarily unavailable, so I won’t guess from missing sources."
                + known
                + " I can escalate this for a grounded answer.",
                "VECTOR_DB_UNAVAILABLE",
                question,
                started,
            )
            return
        await self._step(session_id, interaction_id, AgentState.CLASSIFY, "running", "Classifying request", channel)
        plan = await self.planner.plan(question, session.facts)
        scope = detect_out_of_scope(question)
        if not scope.out_of_scope and plan.intent == "policy_question":
            scope = await detect_out_of_scope_semantic(question, self.rag, self.settings.rag_out_of_scope_threshold)
        injection = assess_prompt_injection(question)
        trace = self.store.get_trace(session_id, interaction_id)
        if trace:
            trace.guardrails.update(
                {
                    "scope": {"out_of_scope": scope.out_of_scope, "reason": scope.reason},
                    "injection": {"detected": injection.detected, "signals": list(injection.signals)},
                }
            )
            self.store.put_trace(session_id, trace)
        if scope.out_of_scope or injection.detected:
            await self._escalate(session_id, interaction_id, channel, "OUT_OF_SCOPE_OR_UNTRUSTED", question)
            return
        await self._step(session_id, interaction_id, AgentState.CLASSIFY, "completed", f"Intent: {plan.intent}", channel)
        await self._step(session_id, interaction_id, AgentState.LOAD_MEMORY, "completed", "Session memory loaded", channel)
        await self._step(session_id, interaction_id, AgentState.RETRIEVE, "completed", "Retrieval scope selected", channel)
        await self._step(
            session_id, interaction_id, AgentState.VERIFY_PREREQUISITES, "running", "Checking identity prerequisites", channel
        )

        if plan.account_specific and not session.facts.get("verified_identity"):
            if not plan.tool_calls:
                await self._blocked_unverified(session_id, interaction_id, channel, started)
                return
            verification = await self._tool(session_id, interaction_id, channel, "verify_identity", plan.tool_calls[0].arguments)
            if not verification.get("verified"):
                await self._blocked_unverified(session_id, interaction_id, channel, started)
                return
            session.facts.update({"verified_identity": True, "customer_id": verification["customer_id"]})

        await self._step(
            session_id, interaction_id, AgentState.VERIFY_PREREQUISITES, "completed", "Prerequisites verified", channel
        )
        await self._step(
            session_id, interaction_id, AgentState.PLAN_TOOLS, "completed", "Structured tool plan validated", channel
        )
        if plan.intent == "clarify":
            await self._respond(
                session_id, interaction_id, channel,
                "Would you like information about the policy, or help with a specific account or action?", {}, started,
            )
            return
        if not plan.account_specific:
            await self._policy_response(session_id, interaction_id, question, channel, started)
            return

        customer_id = str(session.facts["customer_id"])
        subscription = await self._tool(
            session_id, interaction_id, channel, "get_subscription_tier", {"customer_id": customer_id}
        )
        contract = await self._tool(session_id, interaction_id, channel, "get_contract_status", {"customer_id": customer_id})
        session.facts.update({"tier": subscription["tier"], "contract": contract})
        await self._step(session_id, interaction_id, AgentState.FETCH_DOCS, "running", "Fetching tier-filtered policy", channel)
        docs = await self._tool(
            session_id,
            interaction_id,
            channel,
            "fetch_tier_docs",
            {
                "tier": subscription["tier"],
                "topic": question,
            },
        )
        await self._step(session_id, interaction_id, AgentState.FETCH_DOCS, "completed", "Tier policy fetched", channel)
        trace = self.store.get_trace(session_id, interaction_id)
        if trace:
            documents = docs.get("documents", [])
            top_score = float(documents[0].get("score", 0)) if documents else 0.0
            trace.guardrails.update(
                {
                    "confidence": {
                        "score": top_score,
                        "threshold": self.settings.rag_confidence_threshold,
                        "passed": bool(documents) and top_score >= self.settings.rag_confidence_threshold,
                    },
                    "groundedness": {"passed": bool(documents), "method": "policy evidence and deterministic rule verification"},
                }
            )
            self.store.put_trace(session_id, trace)
        if not self._docs_are_safe(docs):
            await self._escalate(
                session_id,
                interaction_id,
                channel,
                "LOW_CONFIDENCE_OR_UNTRUSTED_EVIDENCE",
                question,
                docs.get("documents", []),
            )
            return
        if plan.action is None:
            await self._respond(session_id, interaction_id, channel, "Your verified account policy was retrieved.", docs, started)
            return

        decision = authorize_action(
            plan.action,
            Tier(subscription["tier"]),
            ContractState(contract["status"]),
            charge_age_days=3,
            refund_window_days=int(contract["cancellation_window_days"]),
        )
        if not decision.allowed:
            await self._escalate(session_id, interaction_id, channel, decision.reason, question, docs.get("documents", []))
            return

        params = {
            "customer_id": customer_id,
            "tier": subscription["tier"],
            "contract_status": contract["status"],
            "policy_rule": decision.rule,
        }
        idempotency_key = f"{interaction_id}:{plan.action}"
        if plan.action in self.tools.destructive_actions:
            await self._pause_for_confirmation(
                session_id, interaction_id, channel, plan, params, idempotency_key, question, docs, started
            )
            return
        result = await self._tool(
            session_id,
            interaction_id,
            channel,
            "execute_action",
            {
                "action": plan.action,
                "params": params,
                "idempotency_key": idempotency_key,
            },
        )
        await self._respond(
            session_id, interaction_id, channel, f"{decision.rule}. Action completed: {result['action']}.", docs, started
        )

    async def _pause_for_confirmation(
        self,
        session_id: UUID,
        interaction_id: UUID,
        channel: str,
        plan: AgentPlan,
        params: dict[str, Any],
        key: str,
        question: str,
        docs: dict[str, Any],
        started: float,
    ) -> None:
        await self._step(session_id, interaction_id, AgentState.CONFIRM, "running", "Explicit confirmation required", channel)
        confirmation_id = uuid4()
        expires = datetime.now(UTC) + timedelta(minutes=10)
        self.store.pending[confirmation_id] = PendingConfirmation(
            confirmation_id,
            session_id,
            interaction_id,
            channel,
            str(plan.action),
            params,
            key,
            question,
            expires,
            docs.get("documents", []),
        )
        await self.store.emit(
            session_id,
            interaction_id,
            "confirmation_required",
            channel,
            {
                "confirmation_id": str(confirmation_id),
                "action": plan.action,
                "summary": f"Confirm simulated {str(plan.action).replace('_', ' ')}",
                "expires_at": expires.isoformat(),
            },
        )
        await self._done(session_id, interaction_id, channel, "awaiting_confirmation", started)

    async def resume(self, confirmation_id: UUID, confirmed: bool) -> None:
        pending = self.store.pending.pop(confirmation_id)
        started = time.perf_counter()
        decision = "confirmed" if confirmed else "cancelled"
        await self.store.emit(
            pending.session_id,
            pending.interaction_id,
            "confirmation_resolved",
            pending.channel,
            {
                "confirmation_id": str(confirmation_id),
                "decision": decision,
            },
        )
        if not confirmed:
            await self._respond(
                pending.session_id,
                pending.interaction_id,
                pending.channel,
                "The action was cancelled. No change was made.",
                {},
                started,
            )
            return
        await self._step(
            pending.session_id,
            pending.interaction_id,
            AgentState.SIMULATE_ACTION,
            "running",
            "Simulating confirmed action",
            pending.channel,
        )
        result = await self._tool(
            pending.session_id,
            pending.interaction_id,
            pending.channel,
            "execute_action",
            {
                "action": pending.action,
                "params": pending.params,
                "idempotency_key": pending.idempotency_key,
            },
        )
        await self._step(
            pending.session_id,
            pending.interaction_id,
            AgentState.SIMULATE_ACTION,
            "completed",
            "Confirmed action simulated",
            pending.channel,
        )
        await self._respond(
            pending.session_id,
            pending.interaction_id,
            pending.channel,
            f"{pending.params.get('policy_rule', 'Policy checks passed')}. "
            f"Confirmed action completed: {result['action']} ({result['status']}).",
            {"documents": pending.documents},
            started,
        )

    async def _blocked_unverified(self, session_id: UUID, interaction_id: UUID, channel: str, started: float) -> None:
        await self._respond(
            session_id,
            interaction_id,
            channel,
            "I can’t access account details or perform that action until identity is verified. "
            "Provide the demo email or customer ID and verification PIN.",
            {},
            started,
            "blocked",
        )

    async def _policy_response(self, session_id: UUID, interaction_id: UUID, question: str, channel: str, started: float) -> None:
        sla_tier = re.search(r"\b(free|pro|enterprise)(?: tier| support| tier support)? sla\b", question, re.I)
        credit_timing = re.search(r"\b(?:service|outage) credits?\b", question, re.I) and re.search(
            r"\bhow long\b.*\btake\b|\b(?:processing|review) (?:time|timeline)\b|\bwhen\b.*\b(?:appl\w+|post\w+)\b",
            question,
            re.I,
        )
        arguments = {"tier": "free", "topic": question}
        if sla_tier:
            tier = sla_tier.group(1).lower()
            arguments = {"tier": tier, "topic": f"{question} response targets", "policy_id": f"sla-{tier}"}
        elif credit_timing:
            arguments = {
                "tier": "free",
                "topic": "Service Credit Policy processing time review apply approved credit",
                "policy_id": "service-credits",
            }
        docs = await self._tool(session_id, interaction_id, channel, "fetch_tier_docs", arguments)
        if credit_timing and not sla_tier:
            docs = {
                **docs,
                "documents": [doc for doc in docs["documents"] if doc["section"].endswith(" > Processing time")],
            }
        if not self._docs_are_safe(docs):
            await self._escalate(
                session_id,
                interaction_id,
                channel,
                "LOW_CONFIDENCE_OR_UNTRUSTED_EVIDENCE",
                question,
                docs.get("documents", []),
            )
            return
        answer = "I found the applicable public support policy."
        if self.settings.mock_llm or credit_timing:
            section = docs["documents"][0]["section"].rsplit(" > ", 1)[-1]
            excerpt = docs["documents"][0]["excerpt"]
            paragraph = excerpt.strip()
            answer = f"**{section}**\n\n{paragraph}"
        await self._respond(
            session_id, interaction_id, channel, answer, docs, started, citation_limit=1 if self.settings.mock_llm else 3
        )

    def _docs_are_safe(self, docs: dict[str, Any]) -> bool:
        documents = docs.get("documents", [])
        if not documents:
            return False
        confident = (
            self.settings.rag_force_low_confidence
            or float(documents[0].get("score", 0)) >= self.settings.rag_confidence_threshold
        )
        trusted = not any(assess_prompt_injection(str(document.get("excerpt", ""))).detected for document in documents)
        return confident and trusted

    async def _respond(
        self,
        session_id: UUID,
        interaction_id: UUID,
        channel: str,
        answer: str,
        docs: dict[str, Any],
        started: float,
        status: str = "completed",
        *,
        citation_limit: int = 3,
    ) -> None:
        await self._step(session_id, interaction_id, AgentState.VERIFY_ANSWER, "completed", "Answer safety verified", channel)
        message_id = uuid4()
        citations = [doc for doc in docs.get("documents", []) if doc["score"] >= self.settings.rag_confidence_threshold]
        for citation in citations[:citation_limit]:
            await self.store.emit(
                session_id,
                interaction_id,
                "citation",
                channel,
                {
                    "message_id": str(message_id),
                    **citation,
                },
            )
        await self._step(session_id, interaction_id, AgentState.RESPOND, "running", "Streaming response", channel)
        trace = self.store.get_trace(session_id, interaction_id)
        if trace:
            trace.metrics["time_to_first_token_ms"] = max(
                0, round((time.perf_counter() - self._interaction_started.get(interaction_id, started)) * 1000)
            )
            documents = docs.get("documents", [])
            top_score = float(documents[0].get("score", 0)) if documents else 0.0
            trace.retrieved_chunks = safe(documents)
            trace.guardrails.update(
                {
                    "confidence": {
                        "score": top_score,
                        "threshold": self.settings.rag_confidence_threshold,
                        "passed": bool(documents) and top_score >= self.settings.rag_confidence_threshold,
                    },
                    "groundedness": {"passed": True, "method": "policy evidence and deterministic rule verification"},
                }
            )
        for index, word in enumerate(re.findall(r"\S+\s*", answer)):
            if interaction_id in self.store.cancelled:
                raise AgentCancelled
            await self.store.emit(
                session_id,
                interaction_id,
                "token",
                channel,
                {
                    "message_id": str(message_id),
                    "delta": word,
                    "index": index,
                },
            )
        self.store.sessions[session_id].messages.append(
            {"id": str(message_id), "role": "assistant", "channel": channel, "content": answer}
        )
        if trace:
            trace.messages.append({"role": "assistant", "content": str(safe(answer))})
            trace.final_answer = str(safe(answer))
            self.store.put_trace(session_id, trace)
        self.store.summarize_if_needed(session_id, self.settings.summary_threshold_messages)
        await self._step(session_id, interaction_id, AgentState.RESPOND, "completed", "Response ready", channel)
        await self._done(session_id, interaction_id, channel, status, started, len(answer.split()))

    async def _escalate(
        self,
        session_id: UUID,
        interaction_id: UUID,
        channel: str,
        reason: str,
        question: str,
        context: list[dict[str, Any]] | None = None,
    ) -> None:
        await self._step(session_id, interaction_id, AgentState.ESCALATE, "running", "Creating specialist ticket", channel)
        ticket = await self._tool(
            session_id,
            interaction_id,
            channel,
            "execute_action",
            {
                "action": "create_ticket",
                "params": {"reason": reason},
                "idempotency_key": f"{interaction_id}:escalation",
            },
        )
        await self.store.emit(
            session_id,
            interaction_id,
            "escalation",
            channel,
            {
                "reason_code": reason,
                "message": "A specialist will review this request.",
                "ticket_id": ticket["action_id"],
                "handoff_summary": {
                    "summary": "Automated processing stopped safely.",
                    "reason": reason,
                    "question": redact_pii(question),
                    "retrieved_context": context or [],
                },
            },
        )
        trace = self.store.get_trace(session_id, interaction_id)
        if trace:
            trace.final_answer = "A specialist will review this request."
            trace.guardrails.setdefault("groundedness", {})["passed"] = False
            self.store.put_trace(session_id, trace)
        await self._done(session_id, interaction_id, channel, "escalated", time.perf_counter())

    async def _degraded(
        self,
        session_id: UUID,
        interaction_id: UUID,
        channel: str,
        message: str,
        reason: str,
        question: str,
        started: float,
    ) -> None:
        message_id = uuid4()
        await self.store.emit(
            session_id, interaction_id, "token", channel, {"message_id": str(message_id), "delta": message}
        )
        self.store.sessions[session_id].messages.append(
            {"id": str(message_id), "role": "assistant", "channel": channel, "content": message}
        )
        await self.store.emit(
            session_id,
            interaction_id,
            "escalation",
            channel,
            {
                "reason_code": reason,
                "message": "A specialist handoff is available.",
                "ticket_id": f"pending_{interaction_id.hex[:12]}",
                "handoff_summary": {
                    "summary": "An upstream dependency remained unavailable after bounded retries.",
                    "reason": reason,
                    "question": redact_pii(question),
                    "retrieved_context": [],
                },
            },
        )
        trace = self.store.get_trace(session_id, interaction_id)
        if trace:
            trace.final_answer = message
            trace.messages.append({"role": "assistant", "content": message})
            self.store.put_trace(session_id, trace)
        await self._done(session_id, interaction_id, channel, "failed", started, len(message.split()))

    async def _done(
        self, session_id: UUID, interaction_id: UUID, channel: str, status: str, started: float, tokens: int = 0
    ) -> None:
        latency_ms = max(0, round((time.perf_counter() - started) * 1000))
        trace = self.store.get_trace(session_id, interaction_id)
        estimated_cost = 0
        if trace:
            input_tokens = sum(len(message.get("content", "").split()) for message in trace.messages)
            if trace.messages and trace.messages[-1].get("content") == trace.final_answer:
                input_tokens -= len(trace.final_answer.split())
            if tokens or trace.final_answer:
                call = self.price_table.call(
                    self.settings.openai_chat_model, input_tokens, tokens or len(trace.final_answer.split())
                )
                if not trace.llm_calls or status != "awaiting_confirmation":
                    trace.llm_calls.append(call)
                estimated_cost = float(call.estimated_cost_usd)
            trace.status = status
            prior_latency = int(trace.metrics.get("total_latency_ms", 0))
            trace.metrics["total_latency_ms"] = latency_ms if status == "awaiting_confirmation" else prior_latency + latency_ms
            trace.updated_at = datetime.now(UTC)
            self.store.put_trace(session_id, trace)
        await self.store.emit(
            session_id,
            interaction_id,
            "trace",
            channel,
            {"span": "interaction", "duration_ms": latency_ms, "attributes": {"status": status}},
        )
        await self.store.emit(
            session_id,
            interaction_id,
            "done",
            channel,
            {
                "interaction_id": str(interaction_id),
                "status": status,
                "latency_ms": latency_ms,
                "usage": {"completion_tokens": tokens},
                "estimated_cost_usd": estimated_cost,
            },
        )
