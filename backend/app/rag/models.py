from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

Tier = Literal["free", "pro", "enterprise", "all"]


class PolicyMetadata(BaseModel):
    policy_id: str
    title: str
    tier: Tier
    category: str
    version: str
    effective_date: date
    expires_date: date | None = None
    supersedes: str | None = None


class PolicyDocument(BaseModel):
    metadata: PolicyMetadata
    body: str
    source_path: str
    checksum: str


class PolicyChunk(BaseModel):
    policy_id: str
    chunk_id: str
    title: str
    text: str
    source: str
    tier: Tier
    category: str
    version: str
    effective_date: date
    expires_date: date | None = None
    section_path: str
    token_count: int
    chunk_size: int
    chunk_overlap: int
    embedding: list[float] = Field(default_factory=list)


class RetrievalResult(BaseModel):
    chunk: PolicyChunk
    score: float = Field(ge=0, le=1)


class Citation(BaseModel):
    policy_id: str
    chunk_id: str
    title: str
    section: str
    excerpt: str
    relevance: float


class HandoffSummary(BaseModel):
    summary: str
    reason_code: str
    question: str
    retrieved_context: list[dict[str, str | float]]


class GroundedAnswer(BaseModel):
    text: str
    citations: list[Citation]
