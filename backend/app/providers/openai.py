from collections.abc import AsyncIterator, Sequence

from openai import AsyncOpenAI

from app.providers.interfaces import Completion, Usage


class OpenAILLM:
    def __init__(self, api_key: str, model: str = "gpt-4o-mini") -> None:
        self.client = AsyncOpenAI(api_key=api_key)
        self.model = model
        self._usage = Usage(0, 0)

    async def complete(self, messages: Sequence[dict[str, str]]) -> Completion:
        response = await self.client.chat.completions.create(model=self.model, messages=list(messages))  # type: ignore[arg-type]
        raw = response.usage
        self._usage = Usage(raw.prompt_tokens if raw else 0, raw.completion_tokens if raw else 0)
        return Completion(response.choices[0].message.content or "", self._usage)

    async def stream(self, messages: Sequence[dict[str, str]]) -> AsyncIterator[str]:
        stream = await self.client.chat.completions.create(model=self.model, messages=list(messages), stream=True)  # type: ignore[arg-type]
        async for chunk in stream:
            if text := chunk.choices[0].delta.content:
                yield text

    def usage(self) -> Usage:
        return self._usage


class OpenAIEmbeddings:
    def __init__(self, api_key: str, model: str = "text-embedding-3-small") -> None:
        self.client = AsyncOpenAI(api_key=api_key)
        self.model = model

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        response = await self.client.embeddings.create(model=self.model, input=list(texts))
        return [item.embedding for item in response.data]
