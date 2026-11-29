import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.events.models import Channel, EventType, SupportEvent


@dataclass
class Session:
    id: UUID
    token: str
    created_at: datetime
    expires_at: datetime
    messages: list[dict[str, Any]] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)


class MemoryStore:
    """Mock-first store. The SQL schema mirrors this contract for hosted persistence."""

    def __init__(self) -> None:
        self.sessions: dict[UUID, Session] = {}
        self.events: dict[UUID, list[SupportEvent]] = defaultdict(list)
        self.queues: dict[UUID, set[asyncio.Queue[SupportEvent]]] = defaultdict(set)
        self.cancelled: set[UUID] = set()
        self.actions: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    async def create_session(self, ttl_days: int) -> Session:
        now = datetime.now(UTC)
        session = Session(uuid4(), uuid4().hex, now, now + timedelta(days=ttl_days))
        self.sessions[session.id] = session
        return session

    def authorize(self, session_id: UUID, token: str) -> Session:
        session = self.sessions.get(session_id)
        if not session or session.token != token or session.expires_at < datetime.now(UTC):
            raise PermissionError("Invalid or expired session")
        return session

    async def emit(self, session_id: UUID, interaction_id: UUID, event_type: EventType,
                   channel: Channel, payload: dict[str, Any]) -> SupportEvent:
        async with self._lock:
            event = SupportEvent(session_id=session_id, interaction_id=interaction_id,
                                 sequence=len(self.events[session_id]) + 1, type=event_type,
                                 channel=channel, payload=payload)
            self.events[session_id].append(event)
        for queue in tuple(self.queues[session_id]):
            await queue.put(event)
        return event

    def subscribe(self, session_id: UUID) -> asyncio.Queue[SupportEvent]:
        queue: asyncio.Queue[SupportEvent] = asyncio.Queue()
        self.queues[session_id].add(queue)
        return queue

    def unsubscribe(self, session_id: UUID, queue: asyncio.Queue[SupportEvent]) -> None:
        self.queues[session_id].discard(queue)


store = MemoryStore()

