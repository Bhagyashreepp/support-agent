from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

EventType = Literal[
    "session_started",
    "message_created",
    "step",
    "token",
    "tool_start",
    "tool_progress",
    "tool_result",
    "tool_error",
    "confirmation_required",
    "confirmation_resolved",
    "citation",
    "escalation",
    "trace",
    "error",
    "done",
    "voice_session_started",
    "voice_input_started",
    "voice_input_stopped",
    "voice_transcript_partial",
    "voice_transcript_final",
    "voice_response_started",
    "voice_audio_chunk",
    "voice_response_interrupted",
    "voice_response_completed",
    "voice_error",
    "voice_heartbeat",
]
Channel = Literal["chat", "voice", "system"]


class SupportEvent(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    event_id: UUID = Field(default_factory=uuid4)
    session_id: UUID
    interaction_id: UUID
    sequence: int = Field(ge=1)
    type: EventType
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    channel: Channel
    payload: dict[str, Any]


class ConfirmationRequiredPayload(BaseModel):
    confirmation_id: UUID
    action: Literal["issue_refund", "cancel_subscription", "upgrade_plan", "create_ticket", "service_credit"]
    summary: str
    expires_at: datetime


class ErrorPayload(BaseModel):
    code: str
    message: str
    retryable: bool = False


class TokenPayload(BaseModel):
    message_id: UUID
    delta: str


class CitationPayload(BaseModel):
    message_id: UUID
    policy_id: UUID
    chunk_id: UUID
    title: str
    excerpt: str
    source: str
