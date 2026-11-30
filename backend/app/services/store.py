import asyncio
import base64
import hashlib
import hmac
import json
from collections import defaultdict
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.events.models import Channel, EventType, SupportEvent
from app.guardrails.redaction import redact_pii
from app.observability.models import InteractionTrace
from app.resilience import CircuitBreaker


@dataclass
class Session:
    id: UUID
    token: str
    created_at: datetime
    expires_at: datetime
    messages: list[dict[str, Any]] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    summary: str = ""


@dataclass
class PendingConfirmation:
    confirmation_id: UUID
    session_id: UUID
    interaction_id: UUID
    channel: str
    action: str
    params: dict[str, Any]
    idempotency_key: str
    question: str
    expires_at: datetime
    documents: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ChaosState:
    modes: set[str] = field(default_factory=set)
    tool: str | None = None

    def enabled(self, mode: str, tool: str | None = None) -> bool:
        return mode in self.modes and (mode != "tool_failure" or self.tool in {None, tool})


class MemoryStore:
    """Mock-first persistence adapter mirroring the SQL persistence contract."""

    def __init__(self) -> None:
        self.sessions: dict[UUID, Session] = {}
        self.events: dict[UUID, list[SupportEvent]] = defaultdict(list)
        self.queues: dict[UUID, set[asyncio.Queue[SupportEvent]]] = defaultdict(set)
        self.cancelled: set[UUID] = set()
        self.actions: dict[str, dict[str, Any]] = {}
        self.pending: dict[UUID, PendingConfirmation] = {}
        self.traces: dict[UUID, dict[UUID, InteractionTrace]] = defaultdict(dict)
        self.chaos: dict[UUID, ChaosState] = defaultdict(ChaosState)
        self.breakers: dict[UUID, dict[str, CircuitBreaker]] = defaultdict(dict)
        self._lock = asyncio.Lock()
        self._session_secret = "local-development-secret-at-least-32-characters"

    def breaker(self, session_id: UUID, upstream: str, threshold: int = 2, recovery: float = 5.0) -> CircuitBreaker:
        if upstream not in self.breakers[session_id]:
            self.breakers[session_id][upstream] = CircuitBreaker(
                upstream, failure_threshold=threshold, recovery_seconds=recovery
            )
        return self.breakers[session_id][upstream]

    def breaker_snapshots(self, session_id: UUID) -> list[dict[str, object]]:
        return [item.snapshot() for item in self.breakers[session_id].values()]

    def _sign(self, session_id: UUID, expires_at: datetime) -> str:
        payload = f"{session_id}.{int(expires_at.timestamp())}"
        signature = hmac.new(self._session_secret.encode(), payload.encode(), hashlib.sha256).digest()
        encoded = base64.urlsafe_b64encode(signature).decode().rstrip("=")
        return f"{payload}.{encoded}"

    async def create_session(self, ttl_days: int, secret: str | None = None) -> Session:
        if secret:
            self._session_secret = secret
        now = datetime.now(UTC)
        session_id = uuid4()
        expires = now + timedelta(days=ttl_days)
        session = Session(session_id, self._sign(session_id, expires), now, expires)
        self.sessions[session.id] = session
        return session

    def authorize(self, session_id: UUID, token: str) -> Session:
        session = self.sessions.get(session_id)
        expected = self._sign(session_id, session.expires_at) if session else ""
        if not session or not hmac.compare_digest(expected, token) or session.expires_at < datetime.now(UTC):
            raise PermissionError("Invalid or expired session")
        return session

    async def emit(
        self, session_id: UUID, interaction_id: UUID, event_type: EventType, channel: Channel, payload: dict[str, Any]
    ) -> SupportEvent:
        async with self._lock:
            event = SupportEvent(
                session_id=session_id,
                interaction_id=interaction_id,
                sequence=len(self.events[session_id]) + 1,
                type=event_type,
                channel=channel,
                payload=payload,
            )
            self.events[session_id].append(event)
        for queue in tuple(self.queues[session_id]):
            await queue.put(event)
        return event

    def put_trace(self, session_id: UUID, trace: InteractionTrace) -> None:
        # Redact at the persistence boundary so no caller can accidentally store raw sensitive data.
        self.traces[session_id][trace.interaction_id] = InteractionTrace.model_validate(redact_pii(trace.model_dump()))

    def get_trace(self, session_id: UUID, interaction_id: UUID) -> InteractionTrace | None:
        return self.traces.get(session_id, {}).get(interaction_id)

    def trace_page(self, session_id: UUID, offset: int, limit: int) -> tuple[list[InteractionTrace], int]:
        values = sorted(self.traces.get(session_id, {}).values(), key=lambda item: item.created_at, reverse=True)
        return values[offset : offset + limit], len(values)

    async def stream_events(self, session_id: UUID, after: int = 0, live: bool = True) -> AsyncIterator[SupportEvent | None]:
        queue: asyncio.Queue[SupportEvent] = asyncio.Queue()
        self.queues[session_id].add(queue)
        try:
            for event in self.events[session_id]:
                if event.sequence > after:
                    yield event
            while live:
                try:
                    yield await asyncio.wait_for(queue.get(), 15)
                except TimeoutError:
                    yield None
        finally:
            self.queues[session_id].discard(queue)

    def summarize_if_needed(self, session_id: UUID, threshold: int) -> None:
        session = self.sessions[session_id]
        if len(session.messages) <= threshold:
            return
        older = session.messages[:-threshold]
        session.summary = " | ".join(f"{item['role']}: {item['content'][:120]}" for item in older)[-2000:]
        session.messages = session.messages[-threshold:]

    def serialize_pending(self, value: PendingConfirmation) -> str:
        return json.dumps({"confirmation_id": str(value.confirmation_id), "action": value.action})


store = MemoryStore()
