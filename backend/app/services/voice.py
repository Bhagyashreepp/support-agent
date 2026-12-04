import asyncio
import json
import re
import time
from collections import deque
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
from app.resilience import ResilientCall, RetryPolicy, UpstreamUnavailable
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


@dataclass
class SpeechSegment:
    text: str
    start_ms: int
    end_ms: int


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
    utterance_started_at: float | None = None
    response_wait_started_at: float | None = None
    stt_latency_ms: int = 0
    time_to_first_audio_ms: int | None = None
    tts_latency_ms: int = 0
    interruption_count: int = 0
    speech_segments: list[SpeechSegment] = field(default_factory=list)
    armed_confirmation_id: UUID | None = None
    confirmation_prompt_id: UUID | None = None
    rate_hits: deque[float] = field(default_factory=deque)
    stt_breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    tts_breaker: CircuitBreaker = field(default_factory=CircuitBreaker)
    _send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send_event(self, event_type: str, payload: dict[str, Any], interaction_id: UUID | None = None) -> None:
        event = await self.store.emit(
            self.session_id,
            interaction_id or self.interaction_id,
            event_type,
            "voice",
            payload,  # type: ignore[arg-type]
        )
        async with self._send_lock:
            await self.websocket.send_json(event.model_dump(mode="json"))

    async def replay(self, after: int) -> None:
        for event in self.store.events[self.session_id]:
            if event.sequence > after:
                await self.websocket.send_json(event.model_dump(mode="json"))

    async def run(self, after: int = 0, accepted: bool = False) -> None:
        if not accepted:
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
                try:
                    packet = await asyncio.wait_for(self.websocket.receive(), timeout=self.settings.voice_idle_timeout_seconds)
                except TimeoutError:
                    await self._error("idle_timeout", "Voice connection closed after inactivity.", "text")
                    await self.websocket.close(code=4408)
                    return
                if not self._allow_packet():
                    await self._error("rate_limited", "Voice input rate limit exceeded.", "text")
                    await self.websocket.close(code=4429)
                    return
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

    def _allow_packet(self) -> bool:
        now = time.monotonic()
        while self.rate_hits and self.rate_hits[0] <= now - 60:
            self.rate_hits.popleft()
        if len(self.rate_hits) >= self.settings.voice_rate_limit_per_minute:
            return False
        self.rate_hits.append(now)
        return True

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
            # Speech heard while the confirmation prompt is still playing is
            # barge-in/echo, never an authorization for a destructive action.
            self.confirmation_prompt_id = None
            self.state = VoiceState.LISTENING
            self.utterance_started_at = time.monotonic()
            self.response_wait_started_at = None
            self.stt_latency_ms = 0
            self.time_to_first_audio_ms = None
            self.interruption_count = 0
            self.active_message_id = None
            self.speech_segments.clear()
            self.utterance_id = UUID(str(data.get("utterance_id", uuid4())))
            self.audio.clear()
            await self.send_event("voice_input_started", {"utterance_id": str(self.utterance_id), "state": self.state})
        elif kind == "speech_end":
            await self._finish_utterance(data.get("scripted_transcript"), data.get("browser_transcript"))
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
        if self._utterance_duration_exceeded():
            await self._reject_long_utterance()
            return
        if len(self.audio) + len(frame) > self.settings.voice_max_utterance_bytes:
            await self._error("utterance_too_large", "Utterance exceeded the duration limit.", "text")
            self.audio.clear()
            self.state = VoiceState.IDLE
            return
        self.audio.extend(frame)
        if not isinstance(self.stt, MockSTT) and self.stt_breaker.allow():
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

    def _utterance_duration_exceeded(self) -> bool:
        return bool(
            self.utterance_started_at and time.monotonic() - self.utterance_started_at > self.settings.voice_max_utterance_seconds
        )

    async def _reject_long_utterance(self) -> None:
        await self._error("utterance_too_long", "Utterance exceeded the maximum duration.", "text")
        self.audio.clear()
        self.state = VoiceState.IDLE

    async def _finish_utterance(self, scripted_text: str | None, browser_text: object = None) -> None:
        if self.state != VoiceState.LISTENING or self.utterance_id is None:
            await self._error("no_active_utterance", "No active utterance to finish.", "text")
            return
        if self._utterance_duration_exceeded():
            await self._reject_long_utterance()
            return
        await self.send_event("voice_input_stopped", {"utterance_id": str(self.utterance_id), "state": "thinking"})
        if browser_text is not None and (
            not isinstance(browser_text, str) or not browser_text.strip() or len(browser_text) > 4000
        ):
            self.state = VoiceState.IDLE
            await self._error("invalid_transcript", "Browser transcript was empty or too long. Continue in text chat.", "text")
            return
        if not self.audio and not scripted_text and not browser_text:
            self.state = VoiceState.IDLE
            await self._error("empty_utterance", "No speech audio was received.", "web_speech")
            return
        self.state = VoiceState.THINKING
        self.response_wait_started_at = time.monotonic()
        self.generation += 1
        generation = self.generation
        audio = bytes(self.audio)
        utterance_id = self.utterance_id
        if isinstance(browser_text, str):
            self.generation_task = asyncio.create_task(self._answer_transcript(browser_text.strip(), utterance_id, generation))
        else:
            self.generation_task = asyncio.create_task(
                self._transcribe_and_answer(audio, scripted_text, utterance_id, generation)
            )

    async def _transcribe_and_answer(self, audio: bytes, scripted_text: str | None, utterance_id: UUID, generation: int) -> None:
        if isinstance(self.stt, MockSTT) and not scripted_text and not self.store.chaos[self.session_id].enabled("stt_failure"):
            self.state = VoiceState.IDLE
            await self._error(
                "mock_stt_requires_browser",
                "Mock mode cannot transcribe live audio. Repeat your question using browser speech or type it in chat.",
                "web_speech",
            )
            return
        breaker = self.store.breaker(
            self.session_id, "stt", self.settings.circuit_failure_threshold, self.settings.circuit_recovery_seconds
        )
        policy = RetryPolicy(
            timeout_seconds=self.settings.upstream_timeout_seconds,
            max_attempts=self.settings.upstream_max_attempts,
            base_delay_seconds=self.settings.upstream_backoff_seconds,
        )

        async def transcribe() -> str:
            if self.store.chaos[self.session_id].enabled("stt_failure"):
                raise UpstreamUnavailable("stt", "injected")
            return await self.stt.transcribe(audio, scripted_text)
        try:
            stt_started = time.perf_counter()
            transcript = await ResilientCall("stt", breaker, policy).run(transcribe)
            self.stt_latency_ms = round((time.perf_counter() - stt_started) * 1000)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.state = VoiceState.IDLE
            await self._voice_degraded(
                "stt",
                "stt_unavailable",
                "Server speech recognition failed after retrying. Using browser speech recognition.",
                "web_speech",
            )
            return
        await self._answer_transcript(transcript, utterance_id, generation)

    async def _answer_transcript(self, transcript: str, utterance_id: UUID, generation: int) -> None:
        if generation != self.generation:
            return
        self.interaction_id = uuid4()
        message_id = str(uuid4())
        self.store.sessions[self.session_id].messages.append(
            {"id": message_id, "role": "user", "channel": "voice", "content": transcript}
        )
        await self.send_event(
            "voice_transcript_final",
            {
                "utterance_id": str(utterance_id),
                "message_id": message_id,
                "text": transcript,
                "stt_latency_ms": self.stt_latency_ms,
            },
            self.interaction_id,
        )
        if self.armed_confirmation_id and transcript.strip().casefold() in {
            "yes",
            "yes confirm",
            "confirm",
            "confirm it",
        }:
            confirmation_id = self.armed_confirmation_id
            self.armed_confirmation_id = None
            cursor = len(self.store.events[self.session_id])
            await AgentRunner(self.store, self.settings).resume(confirmation_id, True)
            for event in self.store.events[self.session_id][cursor:]:
                async with self._send_lock:
                    await self.websocket.send_json(event.model_dump(mode="json"))
            self.state = VoiceState.IDLE
            return
        self.armed_confirmation_id = None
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
                pending = next((item for item in self.store.pending.values() if item.interaction_id == interaction_id), None)
                if pending:
                    text = f"Confirmation required. Confirm simulated {pending.action.replace('_', ' ')} on screen."
                    self.confirmation_prompt_id = pending.confirmation_id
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
        breaker = self.store.breaker(
            self.session_id, "tts", self.settings.circuit_failure_threshold, self.settings.circuit_recovery_seconds
        )
        self.state = VoiceState.SPEAKING
        self.active_message_id = message_id
        self.spoken_text = ""
        self.played_through_ms = 0
        self.speech_segments.clear()
        tts_started = time.perf_counter()
        await self.send_event(
            "voice_response_started",
            {
                "message_id": message_id,
                "format": "pcm_s16le",
                "sample_rate": 16000,
                "state": self.state,
                "stt_latency_ms": self.stt_latency_ms,
            },
            interaction_id,
        )
        chunk_sequence = 0
        try:
            for sentence in sentence_chunks(text):
                segment = SpeechSegment(sentence, self.played_through_ms, self.played_through_ms)
                self.speech_segments.append(segment)
                attempts = self.settings.upstream_max_attempts
                emitted_for_sentence = False
                for attempt in range(attempts):
                    try:
                        if not breaker.allow() and attempt == 0:
                            raise UpstreamUnavailable("tts", "circuit_open")
                        if self.store.chaos[self.session_id].enabled("tts_failure"):
                            raise UpstreamUnavailable("tts", "injected")
                        iterator = self.tts.synthesize(sentence).__aiter__()
                        while True:
                            try:
                                chunk = await asyncio.wait_for(
                                    anext(iterator), timeout=self.settings.upstream_timeout_seconds
                                )
                            except StopAsyncIteration:
                                break
                            if generation != self.generation:
                                return
                            emitted_for_sentence = True
                            chunk_sequence += 1
                            duration = round(len(chunk) / 2 / 16000 * 1000)
                            self.played_through_ms += duration
                            segment.end_ms = self.played_through_ms
                            if self.time_to_first_audio_ms is None:
                                origin = self.response_wait_started_at or time.monotonic()
                                self.time_to_first_audio_ms = round((time.monotonic() - origin) * 1000)
                            await self.send_event(
                                "voice_audio_chunk",
                                {
                                    "message_id": message_id,
                                    "chunk_sequence": chunk_sequence,
                                    "duration_ms": duration,
                                    "byte_length": len(chunk),
                                    "time_to_first_audio_ms": self.time_to_first_audio_ms,
                                },
                                interaction_id,
                            )
                            async with self._send_lock:
                                await self.websocket.send_bytes(chunk)
                        breaker.success()
                        break
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        breaker.failure()
                        # Never replay audio already emitted; that would duplicate speech.
                        if emitted_for_sentence or attempt + 1 >= attempts:
                            raise
                        await asyncio.sleep(self.settings.upstream_backoff_seconds * (2**attempt))
                self.spoken_text = f"{self.spoken_text} {sentence}".strip()
            self.state = VoiceState.IDLE
            if self.confirmation_prompt_id is not None:
                self.armed_confirmation_id = self.confirmation_prompt_id
                self.confirmation_prompt_id = None
            self.tts_latency_ms = round((time.perf_counter() - tts_started) * 1000)
            await self.send_event(
                "voice_response_completed",
                {
                    "message_id": message_id,
                    "duration_ms": self.played_through_ms,
                    "tts_latency_ms": self.tts_latency_ms,
                    "stt_latency_ms": self.stt_latency_ms,
                    "time_to_first_audio_ms": self.time_to_first_audio_ms or 0,
                    "interruption_count": self.interruption_count,
                    "state": self.state,
                },
                interaction_id,
            )
            await self._emit_metrics(interaction_id, "completed")
        except asyncio.CancelledError:
            raise
        except Exception:
            self.state = VoiceState.IDLE
            await self._voice_degraded(
                "tts",
                "tts_unavailable",
                "Server speech generation failed after retrying. Using browser speech, then text chat.",
                "web_speech",
            )

    async def cancel_active(self, played_through_ms: int, emit: bool = True) -> None:
        task = self.generation_task
        if not task or task.done():
            return
        self.generation += 1
        self.confirmation_prompt_id = None
        self.interruption_count += 1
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
                    truncated_content = self._text_played_through(played)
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
                    "stt_latency_ms": self.stt_latency_ms,
                    "time_to_first_audio_ms": self.time_to_first_audio_ms,
                    "interruption_count": self.interruption_count,
                    "state": self.state,
                },
            )
            await self._emit_metrics(self.interaction_id, "interrupted")

    def _text_played_through(self, played_ms: int) -> str:
        spoken: list[str] = []
        for segment in self.speech_segments:
            if played_ms >= segment.end_ms and segment.end_ms > segment.start_ms:
                spoken.append(segment.text)
                continue
            if played_ms <= segment.start_ms or segment.end_ms <= segment.start_ms:
                break
            fraction = (played_ms - segment.start_ms) / (segment.end_ms - segment.start_ms)
            words = segment.text.split()
            spoken.extend(words[: max(0, min(len(words), round(len(words) * fraction)))])
            break
        return " ".join(spoken)

    async def _emit_metrics(self, interaction_id: UUID, outcome: str) -> None:
        trace = self.store.get_trace(self.session_id, interaction_id)
        if trace:
            trace.metrics.update(
                {
                    "stt_latency_ms": self.stt_latency_ms,
                    "time_to_first_audio_ms": self.time_to_first_audio_ms or 0,
                    "tts_latency_ms": self.tts_latency_ms,
                    "interruption_count": self.interruption_count,
                }
            )
            self.store.put_trace(self.session_id, trace)
        await self.send_event(
            "trace",
            {
                "span": "voice_turn",
                "attributes": {
                    "outcome": outcome,
                    "stt_latency_ms": self.stt_latency_ms,
                    "time_to_first_audio_ms": self.time_to_first_audio_ms,
                    "interruption_count": self.interruption_count,
                },
            },
            interaction_id,
        )

    async def _error(self, code: str, message: str, fallback: str) -> None:
        await self.send_event("voice_error", {"code": code, "message": message, "fallback": fallback, "state": self.state})

    async def _voice_degraded(self, upstream: str, code: str, message: str, fallback: str) -> None:
        await self.send_event(
            "trace",
            {
                "span": "upstream_resilience",
                "attributes": {
                    "upstream": upstream,
                    "outcome": "degraded",
                    "circuit_state": self.store.breaker(self.session_id, upstream).state.value,
                    "chaos": sorted(self.store.chaos[self.session_id].modes),
                },
            },
        )
        await self._error(code, message, fallback)
        await self.send_event(
            "done",
            {"interaction_id": str(self.interaction_id), "status": "failed", "usage": {"completion_tokens": 0}},
        )
