import asyncio
import json
import logging
import time
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api import routes
from app.core.config import Settings, get_settings
from app.main import app
from app.providers.mock import MockSTT, MockTTS
from app.services.store import store


def _session(client: TestClient) -> dict[str, str]:
    return client.post("/api/v1/sessions").json()


def _json(websocket) -> dict[str, object]:
    return json.loads(websocket.receive_text())


def _path(session: dict[str, str]) -> str:
    return f"/api/v1/sessions/{session['session_id']}/voice"


def _authenticate(websocket, session: dict[str, str], after: int = 0) -> dict[str, object]:
    websocket.send_json({"type": "auth", "token": session["session_token"], "after": after})
    return _json(websocket)


def _receive_until(websocket, event_type: str, limit: int = 100) -> tuple[dict[str, object], list[str], int]:
    kinds: list[str] = []
    binary_frames = 0
    for _ in range(limit):
        raw = websocket.receive()
        if raw.get("bytes") is not None:
            binary_frames += 1
            continue
        if raw.get("text"):
            event = json.loads(raw["text"])
            kinds.append(event["type"])
            if event["type"] == event_type:
                return event, kinds, binary_frames
    raise AssertionError(f"Did not receive {event_type}; saw {kinds}")


def test_live_audio_in_mock_mode_requests_browser_speech() -> None:
    with TestClient(app) as client:
        session = _session(client)
        with client.websocket_connect(_path(session)) as websocket:
            _authenticate(websocket, session)
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            _receive_until(websocket, "voice_input_started")
            websocket.send_bytes(b"\0\0" * 3200)
            websocket.send_json({"type": "speech_end"})
            error, kinds, _binary = _receive_until(websocket, "voice_error")
            assert error["payload"]["code"] == "mock_stt_requires_browser"
            assert error["payload"]["fallback"] == "web_speech"
            assert "voice_transcript_partial" not in kinds
            assert "voice_transcript_final" not in kinds


def test_voice_protocol_mock_pipeline_and_replay() -> None:
    with TestClient(app) as client:
        session = _session(client)
        path = _path(session)
        with client.websocket_connect(path) as websocket:
            started = _authenticate(websocket, session)
            assert started["type"] == "voice_session_started"
            utterance = str(uuid4())
            websocket.send_json({"type": "speech_start", "utterance_id": utterance})
            _started, kinds, binary = _receive_until(websocket, "voice_input_started")
            assert "voice_audio_chunk" not in kinds
            assert binary == 0
            websocket.send_bytes(b"\0\0" * 3200)
            websocket.send_json(
                {"type": "speech_end", "utterance_id": utterance, "scripted_transcript": "What is the refund policy?"}
            )
            kinds: list[str] = []
            completed: dict[str, object] = {}
            for _ in range(100):
                message = websocket.receive()
                if message.get("text"):
                    event = json.loads(message["text"])
                    kinds.append(event["type"])
                    if event["type"] == "voice_response_completed":
                        completed = event
                        break
            assert "voice_transcript_final" in kinds
            assert "voice_transcript_partial" not in kinds
            assert "token" in kinds
            assert "voice_response_started" in kinds
            assert "voice_audio_chunk" in kinds
            assert "voice_response_completed" in kinds
            assert completed["payload"]["stt_latency_ms"] >= 0
            assert completed["payload"]["time_to_first_audio_ms"] >= 0
            assert completed["payload"]["interruption_count"] == 0
        last = len(store.events[UUID(session["session_id"])]) - 2
        with client.websocket_connect(path) as websocket:
            replay = _authenticate(websocket, session, last)
            assert replay["sequence"] > last


def test_barge_in_cancels_generation_and_records_playback() -> None:
    with TestClient(app) as client:
        session = _session(client)
        before = len(store.actions)
        path = _path(session)
        with client.websocket_connect(path) as websocket:
            _authenticate(websocket, session)
            first = str(uuid4())
            websocket.send_json({"type": "speech_start", "utterance_id": first})
            _json(websocket)
            websocket.send_json({"type": "speech_end", "scripted_transcript": "What is the refund policy?"})
            for _ in range(100):
                message = websocket.receive()
                if message.get("text") and json.loads(message["text"])["type"] == "voice_response_started":
                    break
            second = str(uuid4())
            websocket.send_json({"type": "speech_start", "utterance_id": second, "played_through_ms": 50})
            interrupted = {}
            for _ in range(20):
                raw = websocket.receive()
                if raw.get("text"):
                    candidate = json.loads(raw["text"])
                    if candidate["type"] == "voice_response_interrupted":
                        interrupted = candidate
                        break
            assert interrupted["type"] == "voice_response_interrupted"
            assert interrupted["payload"]["played_through_ms"] >= 0
            assert interrupted["payload"]["interruption_count"] == 1
            _started, kinds, binary = _receive_until(websocket, "voice_input_started")
            assert "voice_audio_chunk" not in kinds
            assert binary == 0
        assert len(store.actions) == before
        assistant = next(
            message
            for message in reversed(store.sessions[UUID(session["session_id"])].messages)
            if message.get("role") == "assistant"
        )
        assert assistant["interrupted"] is True
        assert assistant["content"] == interrupted["payload"]["truncated_content"]


class SlowSTT(MockSTT):
    async def transcribe(self, audio: bytes, scripted_text: str | None = None) -> str:
        await asyncio.sleep(1)
        return await super().transcribe(audio, scripted_text)


class PartialTTS(MockTTS):
    async def synthesize(self, text: str):
        yield b"\0\0" * 1600
        await asyncio.sleep(1)
        yield b"\0\0" * 1600


def test_barge_in_during_stt_cancels_superseded_transcript(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes, "providers", lambda settings: (SlowSTT(), MockTTS()))
    with TestClient(app) as client:
        session = _session(client)
        before = len(store.actions)
        path = _path(session)
        with client.websocket_connect(path) as websocket:
            _authenticate(websocket, session)
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            _json(websocket)
            websocket.send_json({"type": "speech_end", "scripted_transcript": "superseded question"})
            assert _json(websocket)["type"] == "voice_input_stopped"
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            assert _json(websocket)["type"] == "voice_response_interrupted"
            _started, kinds, binary = _receive_until(websocket, "voice_input_started")
            assert "voice_audio_chunk" not in kinds
            assert binary == 0
        messages = store.sessions[UUID(session["session_id"])].messages
        assert all(message.get("content") != "superseded question" for message in messages)
        assert len(store.actions) == before


@pytest.mark.parametrize("cancel_at", ["step", "tool_start"])
def test_barge_in_during_thinking_or_tool_has_no_duplicate_action(cancel_at: str) -> None:
    with TestClient(app) as client:
        session = _session(client)
        path = _path(session)
        before = len(store.actions)
        with client.websocket_connect(path) as websocket:
            _authenticate(websocket, session)
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            _json(websocket)
            transcript = "What support policies apply?" if cancel_at == "tool_start" else "What is the refund policy?"
            websocket.send_json({"type": "speech_end", "scripted_transcript": transcript})
            for _ in range(40):
                raw = websocket.receive()
                if raw.get("text") and json.loads(raw["text"])["type"] == cancel_at:
                    break
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            _interrupted, _kinds, binary_before = _receive_until(websocket, "voice_response_interrupted")
            _started, kinds_after, binary_after = _receive_until(websocket, "voice_input_started")
            assert "voice_audio_chunk" not in kinds_after
            assert binary_before + binary_after == 0
        assert len(store.actions) == before


def test_voice_spoken_yes_cannot_confirm_destructive_action() -> None:
    with TestClient(app) as client:
        session = _session(client)
        path = _path(session)
        with client.websocket_connect(path) as websocket:
            _authenticate(websocket, session)
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            _receive_until(websocket, "voice_input_started")
            websocket.send_json(
                {
                    "type": "speech_end",
                    "scripted_transcript": "Refund my last invoice. email: priya.pro@example.test PIN: 333333",
                }
            )
            confirmation, _kinds, _binary = _receive_until(websocket, "confirmation_required")
            pending_id = confirmation["payload"]["confirmation_id"]
            before = len(store.actions)
            assert confirmation["channel"] == "voice"
            _receive_until(websocket, "voice_response_started")
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4()), "played_through_ms": 0})
            _receive_until(websocket, "voice_response_interrupted")
            _receive_until(websocket, "voice_input_started")
            websocket.send_json({"type": "speech_end", "scripted_transcript": "yes"})
            _receive_until(websocket, "voice_transcript_final")
        assert UUID(str(pending_id)) in store.pending
        assert not any(value.get("action") == "issue_refund" for value in list(store.actions.values())[before:])


def test_spoken_confirmation_only_works_after_prompt_completes() -> None:
    with TestClient(app) as client:
        session = _session(client)
        with client.websocket_connect(_path(session)) as websocket:
            _authenticate(websocket, session)
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            _receive_until(websocket, "voice_input_started")
            websocket.send_json(
                {
                    "type": "speech_end",
                    "scripted_transcript": "Refund my last invoice. email: priya.pro@example.test PIN: 333333",
                }
            )
            confirmation, _kinds, _binary = _receive_until(websocket, "confirmation_required")
            _receive_until(websocket, "voice_response_completed")
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            _receive_until(websocket, "voice_input_started")
            websocket.send_json({"type": "speech_end", "scripted_transcript": "yes"})
            resolved, _kinds, _binary = _receive_until(websocket, "confirmation_resolved")
            assert resolved["payload"]["confirmation_id"] == confirmation["payload"]["confirmation_id"]
            assert resolved["payload"]["decision"] == "confirmed"


def test_voice_rejects_query_credentials_and_redacts_auth_logs(caplog: pytest.LogCaptureFixture) -> None:
    with TestClient(app) as client:
        session = _session(client)
        assert "token" not in _path(session)
        caplog.set_level(logging.DEBUG)
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"{_path(session)}?token={session['session_token']}") as websocket:
                websocket.send_json({"type": "auth", "token": "bad"})
                websocket.receive_text()
        assert session["session_token"] not in caplog.text


def test_voice_frame_duration_idle_and_rate_limits() -> None:
    settings = Settings()
    settings.voice_max_frame_bytes = 4
    settings.voice_max_utterance_seconds = 0.001
    settings.voice_idle_timeout_seconds = 0.05
    settings.voice_rate_limit_per_minute = 2
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        with TestClient(app) as client:
            session = _session(client)
            after = len(store.events[UUID(session["session_id"])])
            with client.websocket_connect(_path(session)) as websocket:
                _authenticate(websocket, session, after)
                websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
                _receive_until(websocket, "voice_input_started")
                websocket.send_bytes(b"123456")
                error, _kinds, _binary = _receive_until(websocket, "voice_error")
                assert error["payload"]["code"] == "frame_too_large"

            after = len(store.events[UUID(session["session_id"])])
            with client.websocket_connect(_path(session)) as websocket:
                _authenticate(websocket, session, after)
                websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
                _receive_until(websocket, "voice_input_started")
                time.sleep(0.01)
                websocket.send_json({"type": "speech_end", "scripted_transcript": "too long"})
                error, _kinds, _binary = _receive_until(websocket, "voice_error")
                assert error["payload"]["code"] == "utterance_too_long"

            after = len(store.events[UUID(session["session_id"])])
            with client.websocket_connect(_path(session)) as websocket:
                _authenticate(websocket, session, after)
                error, _kinds, _binary = _receive_until(websocket, "voice_error")
                assert error["payload"]["code"] == "idle_timeout"

            after = len(store.events[UUID(session["session_id"])])
            with client.websocket_connect(_path(session)) as websocket:
                _authenticate(websocket, session, after)
                websocket.send_json({"type": "ping"})
                _receive_until(websocket, "voice_heartbeat")
                websocket.send_json({"type": "ping"})
                _receive_until(websocket, "voice_heartbeat")
                websocket.send_json({"type": "ping"})
                error, _kinds, _binary = _receive_until(websocket, "voice_error")
                assert error["payload"]["code"] == "rate_limited"
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_truncation_uses_played_time_when_tts_is_partially_generated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes, "providers", lambda settings: (MockSTT(), PartialTTS()))
    with TestClient(app) as client:
        session = _session(client)
        with client.websocket_connect(_path(session)) as websocket:
            _authenticate(websocket, session)
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            _receive_until(websocket, "voice_input_started")
            websocket.send_json({"type": "speech_end", "scripted_transcript": "What is the refund policy?"})
            chunk, _kinds, _binary = _receive_until(websocket, "voice_audio_chunk")
            assert websocket.receive_bytes()
            played = chunk["payload"]["duration_ms"] // 2
            websocket.send_json({"type": "interrupt", "played_through_ms": played})
            interrupted, kinds, binary = _receive_until(websocket, "voice_response_interrupted")
            assert interrupted["payload"]["played_through_ms"] == played
            assert interrupted["payload"]["truncated_content"]
            assert "voice_response_completed" not in kinds
            assert binary == 0
        assistant = next(
            message
            for message in reversed(store.sessions[UUID(session["session_id"])].messages)
            if message.get("role") == "assistant"
        )
        assert assistant["content"] == interrupted["payload"]["truncated_content"]
        assert assistant["interrupted"] is True


def test_chat_voice_chat_share_order_and_memory() -> None:
    with TestClient(app) as client:
        session = _session(client)
        headers = {"Authorization": f"Bearer {session['session_token']}"}
        client.post(
            f"/api/v1/sessions/{session['session_id']}/messages",
            headers=headers,
            json={"content": "What is the refund policy?"},
        )
        path = _path(session)
        with client.websocket_connect(path) as websocket:
            _authenticate(websocket, session)
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            _json(websocket)
            websocket.send_json({"type": "speech_end", "scripted_transcript": "Tell me about service credits"})
            for _ in range(100):
                message = websocket.receive()
                if message.get("text") and json.loads(message["text"])["type"] == "voice_response_completed":
                    break
        client.post(
            f"/api/v1/sessions/{session['session_id']}/messages",
            headers=headers,
            json={"content": "And cancellation?"},
        )
        snapshot = client.get(f"/api/v1/sessions/{session['session_id']}", headers=headers).json()
        channels = [message["channel"] for message in snapshot["messages"]]
        assert channels.count("voice") >= 2
        assert channels[-1] == "chat"
