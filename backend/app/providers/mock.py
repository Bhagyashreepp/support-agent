import asyncio
import hashlib
import math
import struct
from collections.abc import AsyncIterator, Sequence

from app.providers.interfaces import Completion, Usage


class InjectedFailure(RuntimeError):
    pass


class MockFailureInjector:
    def __init__(self, mode: str = "") -> None:
        self.mode = mode

    def check(self, operation: str) -> None:
        aliases = {
            "llm": {"llm_timeout", "llm_rate_limit"},
            "embedding": {"vector_db_down"},
            "stt": {"stt_failure"},
            "tts": {"tts_failure"},
        }
        if self.mode == operation or self.mode in aliases.get(operation, set()):
            raise InjectedFailure(self.mode)


class MockLLM:
    def __init__(self, failure_mode: str = "") -> None:
        self.injector = MockFailureInjector(failure_mode)
        self._usage = Usage(0, 0)

    def _answer(self, messages: Sequence[dict[str, str]] | str, context: str = "") -> str:
        del context
        question = messages.lower() if isinstance(messages, str) else (messages[-1]["content"].lower() if messages else "")
        if "credit" in question or "outage" in question:
            return "Eligibility depends on the subscription tier and active contract under the applicable support policy."
        return "Based on the active support policy, here is grounded guidance for your request."

    async def complete(self, messages: Sequence[dict[str, str]]) -> Completion:
        self.injector.check("llm")
        answer = self._answer(messages)
        self._usage = Usage(sum(len(item["content"].split()) for item in messages), len(answer.split()))
        return Completion(answer, self._usage)

    async def stream(self, messages: Sequence[dict[str, str]]) -> AsyncIterator[str]:
        completion = await self.complete(messages)
        for word in completion.text.split():
            await asyncio.sleep(0)
            yield word + " "

    def usage(self) -> Usage:
        return self._usage

    async def stream_answer(self, question: str, context: str) -> AsyncIterator[str]:
        async for token in self.stream([{"role": "system", "content": context}, {"role": "user", "content": question}]):
            yield token

    async def verify(self, answer: str, context: str) -> bool:
        return bool(answer and context)


class MockEmbeddings:
    def __init__(self, failure_mode: str = "") -> None:
        self.injector = MockFailureInjector(failure_mode)

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.injector.check("embedding")
        vectors = []
        for text in texts:
            digest = hashlib.sha256(text.lower().encode()).digest()
            vectors.append([((digest[index % len(digest)] ^ (index * 31 % 256)) - 127.5) / 127.5 for index in range(1536)])
        return vectors


class MockSTT:
    def __init__(self, failure_mode: str = "") -> None:
        self.injector = MockFailureInjector(failure_mode)

    async def partial(self, audio: bytes) -> str | None:
        self.injector.check("stt")
        words = "I need help with a service credit for an outage".split()
        count = min(len(words), max(1, len(audio) // 3200))
        return " ".join(words[:count])

    async def transcribe(self, audio: bytes, scripted_text: str | None = None) -> str:
        self.injector.check("stt")
        await asyncio.sleep(0)
        return scripted_text or "I need help with a service credit for an outage"


class MockTTS:
    def __init__(self, failure_mode: str = "") -> None:
        self.injector = MockFailureInjector(failure_mode)

    async def synthesize(self, text: str) -> AsyncIterator[bytes]:
        self.injector.check("tts")
        sample_rate = 16000
        for offset in range(0, min(max(3200, len(text) * 160), sample_rate * 2), 3200):
            samples = [int(1500 * math.sin(2 * math.pi * 220 * (offset + i) / sample_rate)) for i in range(3200)]
            yield struct.pack(f"<{len(samples)}h", *samples)
            await asyncio.sleep(0.01)
