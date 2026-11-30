from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class Completion:
    text: str
    usage: Usage


class LLMProvider(Protocol):
    async def stream(self, messages: Sequence[dict[str, str]]) -> AsyncIterator[str]: ...
    async def complete(self, messages: Sequence[dict[str, str]]) -> Completion: ...
    def usage(self) -> Usage: ...


class EmbeddingProvider(Protocol):
    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class STTProvider(Protocol):
    async def partial(self, audio: bytes) -> str | None: ...
    async def transcribe(self, audio: bytes, scripted_text: str | None = None) -> str: ...


class TTSProvider(Protocol):
    async def synthesize(self, text: str) -> AsyncIterator[bytes]: ...
