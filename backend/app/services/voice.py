import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketDisconnected

from app.agent.state_machine import AgentRunner
from app.core.config import Settings
from app.providers.interfaces import STTProvider, TTSProvider
from app.providers.mock import MockSTT, MockTTS
from app.providers.openai import OpenAISTT, OpenAITTS
from app.services.store import MemoryStore


class VoiceState(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    INTERRUPTED = "interrupted"


@dataclass
class CircuitBreaker:
    failure_threshold: int = 2
    recovery_seconds: float = 5.0
    failures: int = 0
    opened_at: float | None = None

    def allow(self) -> bool:
        if self.opened_at is None:
            return True
        if time.monotonic() - self.opened_at >= self.recovery_seconds:
            self.opened_at = None
            self.failures = 0
            return True
        return False

    def success(self) -> None:
        self.failures = 0
        self.opened_at = None

    def failure(self) -> None:
        self.failures += 1
        if self.failures >= self.failure_threshold:
            self.opened_at = time.monotonic()


def providers(settings: Settings) -> tuple[STTProvider, TTSProvider]:
    use_real = settings.voice_provider == "openai" or (
        settings.voice_provider == "auto" and not settings.mock_llm and bool(settings.openai_api_key)
    )
    if use_real:
        return (
            OpenAISTT(settings.openai_api_key, settings.openai_stt_model),
            OpenAITTS(settings.openai_api_key, settings.openai_tts_model, settings.openai_tts_voice),
        )
    return MockSTT(settings.failure_mode), MockTTS(settings.failure_mode)


def sentence_chunks(text: str) -> list[str]:
    chunks = [item.strip() for item in re.split(r"(?<=[.!?])\s+", text) if item.strip()]
    return chunks or ([text] if text else [])


@dataclass
class VoiceConnection:
    websocket: WebSocket
    session_id: UUID
    settings: Settings
    store: MemoryStore
    stt: STTProvider
    tts: TTSProvider
    state: VoiceState = VoiceState.IDLE
    interaction_id: UUID = field(default_factory=uuid4)
    utterance_id: UUID | None = None
    audio: bytearray = field(default_factory=bytearray)
    generation: int = 0
    generation_task: asyncio.Task[None] | None = None
    active_message_id: str | None = None
    spoken_text: str = ""
    played_through_ms: int = 0
    stt_breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    tts_breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    _send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send_event(self, event_type: str, payload: dict[str, Any], interaction_id: UUID | None = None) -> None:
        event = await self.store.emit(
            self.session_id, interaction_id or self.interaction_id, event_type, "voice", payload  # type: ignore[arg-type]
        )
        async with self._send_lock:
            await self.websocket.send_json(event.model_dump(mode="json"))

    async def replay(self, after: int) -> None:
        for event in self.store.events[self.session_id]:
            if event.sequence > after:
                await self.websocket.send_json(event.model_dump(mode="json"))

    async def run(self, after: int = 0) -> None:
        await self.websocket.accept()
        await self.replay(after)
        await self.send_event(
            "voice_session_started",
            {
                "voice_session_id": str(uuid4()),
                "format": "pcm_s16le",
                "sample_rate": 16000,
                "state": self.state,
                "max_frame_bytes": self.settings.voice_max_frame_bytes,
            },
        )
        heartbeat = asyncio.create_task(self._heartbeat())
        try:
            while True:
                packet = await self.websocket.receive()
                if packet.get("bytes") is not None:
                    await self._audio_frame(packet["bytes"] or b"")
                    continue
                text = packet.get("text")
                if text is None:
                    continue
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    await self._error("invalid_control", "Invalid voice control JSON.", "text")
                    continue
                await self._control(data)
        except (WebSocketDisconnect, WebSocketDisconnected):
            await self.cancel_active(0, emit=False)
        finally:
            heartbeat.cancel()

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(self.settings.voice_heartbeat_seconds)
            await self.send_event("voice_heartbeat", {"state": self.state})

    async def _control(self, data: dict[str, Any]) -> None:
        kind = data.get("type")
        if kind == "ping":
            await self.send_event("voice_heartbeat", {"state": self.state, "pong": True})
        elif kind == "speech_start":
            played = max(0, int(data.get("played_through_ms", 0)))
            if self.generation_task and not self.generation_task.done():
                await self.cancel_active(played)
            self.state = VoiceState.LISTENING
            self.utterance_id = UUID(str(data.get("utterance_id", uuid4())))
            self.audio.clear()
            await self.send_event("voice_input_started", {"utterance_id": str(self.utterance_id), "state": self.state})
        elif kind == "speech_end":
            await self._finish_utterance(data.get("scripted_transcript"))
        elif kind == "interrupt":
            await self.cancel_active(max(0, int(data.get("played_through_ms", 0))))
        elif kind == "end_voice":
            await self.cancel_active(0, emit=False)
            await self.websocket.close(code=1000)
        else:
            await self._error("unsupported_control", "Unsupported voice control event.", "text")

    async def _audio_frame(self, frame: bytes) -> None:
        if self.state != VoiceState.LISTENING:
            return
        if len(frame) > self.settings.voice_max_frame_bytes:
            await self._error("frame_too_large", "Audio frame exceeds the safe size limit.", "text")
            return
        if len(self.audio) + len(frame) > self.settings.voice_max_utterance_bytes:
            await self._error("utterance_too_large", "Utterance exceeded the duration limit.", "text")
            self.audio.clear()
            self.state = VoiceState.IDLE
            return
        self.audio.extend(frame)
        if self.stt_breaker.allow():
            try:
                partial = await self.stt.partial(bytes(self.audio))
                self.stt_breaker.success()
                if partial:
                    await self.send_event(
                        "voice_transcript_partial",
                        {"utterance_id": str(self.utterance_id), "message_id": str(self.utterance_id), "text": partial},
                    )
            except Exception:
                self.stt_breaker.failure()

    async def _finish_utterance(self, scripted_text: str | None) -> None:
        if self.state != VoiceState.LISTENING or self.utterance_id is None:
            await self._error("no_active_utterance", "No active utterance to finish.", "text")
            return
        await self.send_event("voice_input_stopped", {"utterance_id": str(self.utterance_id), "state": "thinking"})
        if not self.audio and not scripted_text:
            self.state = VoiceState.IDLE
            await self._error("empty_utterance", "No speech audio was received.", "web_speech")
            return
        self.state = VoiceState.THINKING
        self.generation += 1
        generation = self.generation
        audio = bytes(self.audio)
        utterance_id = self.utterance_id
        self.generation_task = asyncio.create_task(
            self._transcribe_and_answer(audio, scripted_text, utterance_id, generation)
        )

    async def _transcribe_and_answer(
        self, audio: bytes, scripted_text: str | None, utterance_id: UUID, generation: int
    ) -> None:
        if not self.stt_breaker.allow():
            await self._error("stt_unavailable", "Server speech recognition is recovering.", "web_speech")
            return
        try:
            transcript = await self.stt.transcribe(audio, scripted_text)
            self.stt_breaker.success()
        except asyncio.CancelledError:
            raise
        except Exception:
            self.stt_breaker.failure()
            self.state = VoiceState.IDLE
            await self._error("stt_unavailable", "Server speech recognition failed.", "web_speech")
            return
        if generation != self.generation:
            return
        self.interaction_id = uuid4()
        message_id = str(uuid4())
        self.store.sessions[self.session_id].messages.append(
            {"id": message_id, "role": "user", "channel": "voice", "content": transcript}
        )
        await self.send_event(
            "voice_transcript_final",
            {"utterance_id": str(utterance_id), "message_id": message_id, "text": transcript},
            self.interaction_id,
        )
        await self._answer(transcript, generation, self.interaction_id)

    async def _answer(self, transcript: str, generation: int, interaction_id: UUID) -> None:
        cursor = len(self.store.events[self.session_id])
        runner_task = asyncio.create_task(
            AgentRunner(self.store, self.settings).run(self.session_id, interaction_id, transcript, "voice")
        )
        stream = self.store.stream_events(self.session_id, cursor)
        try:
            async for event in stream:
                if event is None:
                    continue
                if generation != self.generation:
                    return
                async with self._send_lock:
                    await self.websocket.send_json(event.model_dump(mode="json"))
                if event.interaction_id == interaction_id and event.type == "done":
                    break
            await runner_task
            if generation != self.generation:
                return
            new_messages = [
                item
                for item in self.store.sessions[self.session_id].messages
                if item.get("role") == "assistant" and item.get("channel") == "voice"
            ]
            if new_messages:
                message = new_messages[-1]
                await self._speak(str(message["content"]), str(message["id"]), generation, interaction_id)
            else:
                pending = next(
                    (item for item in self.store.pending.values() if item.interaction_id == interaction_id), None
                )
                if pending:
                    text = f"Confirmation required. Confirm simulated {pending.action.replace('_', ' ')} on screen."
                    await self._speak(text, str(uuid4()), generation, interaction_id)
                else:
                    self.state = VoiceState.IDLE
        except asyncio.CancelledError:
            runner_task.cancel()
            await asyncio.gather(runner_task, return_exceptions=True)
            raise
        finally:
            await stream.aclose()

    async def _speak(self, text: str, message_id: str, generation: int, interaction_id: UUID) -> None:
        if not self.tts_breaker.allow():
            await self._error("tts_unavailable", "Server speech playback is recovering.", "web_speech")
            return
        self.state = VoiceState.SPEAKING
        self.active_message_id = message_id
        self.spoken_text = ""
        self.played_through_ms = 0
        await self.send_event(
            "voice_response_started",
            {"message_id": message_id, "format": "pcm_s16le", "sample_rate": 16000, "state": self.state},
            interaction_id,
        )
        chunk_sequence = 0
        try:
            for sentence in sentence_chunks(text):
                async for chunk in self.tts.synthesize(sentence):
                    if generation != self.generation:
                        return
                    chunk_sequence += 1
                    duration = round(len(chunk) / 2 / 16000 * 1000)
                    self.played_through_ms += duration
                    await self.send_event(
                        "voice_audio_chunk",
                        {
                            "message_id": message_id,
                            "chunk_sequence": chunk_sequence,
                            "duration_ms": duration,
                            "byte_length": len(chunk),
                        },
                        interaction_id,
                    )
                    async with self._send_lock:
                        await self.websocket.send_bytes(chunk)
                self.spoken_text = f"{self.spoken_text} {sentence}".strip()
            self.tts_breaker.success()
            self.state = VoiceState.IDLE
            await self.send_event(
                "voice_response_completed",
                {"message_id": message_id, "duration_ms": self.played_through_ms, "state": self.state},
                interaction_id,
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            self.tts_breaker.failure()
            self.state = VoiceState.IDLE
            await self._error("tts_unavailable", "Server speech generation failed.", "web_speech")

    async def cancel_active(self, played_through_ms: int, emit: bool = True) -> None:
        task = self.generation_task
        if not task or task.done():
            return
        self.generation += 1
        self.store.cancelled.add(self.interaction_id)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self.state = VoiceState.INTERRUPTED
        played = min(max(0, played_through_ms), self.played_through_ms)
        truncated_content = ""
        if self.active_message_id:
            session = self.store.sessions[self.session_id]
            for message in session.messages:
                if message.get("id") == self.active_message_id:
                    ratio = played / self.played_through_ms if self.played_through_ms else 0
                    words = str(message["content"]).split()
                    truncated_content = " ".join(words[: round(len(words) * ratio)])
                    message["content"] = truncated_content
                    message["interrupted"] = True
                    break
        if emit:
            await self.send_event(
                "voice_response_interrupted",
                {
                    "message_id": self.active_message_id or "pending",
                    "reason": "user_speech",
                    "played_through_ms": played,
                    "truncated_content": truncated_content,
                    "state": self.state,
                },
            )

    async def _error(self, code: str, message: str, fallback: str) -> None:
        await self.send_event("voice_error", {"code": code, "message": message, "fallback": fallback, "state": self.state})
