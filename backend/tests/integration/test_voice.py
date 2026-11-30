import asyncio
import json
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import routes
from app.main import app
from app.providers.mock import MockSTT, MockTTS
from app.services.store import store


def _session(client: TestClient) -> dict[str, str]:
    return client.post("/api/v1/sessions").json()


def _json(websocket) -> dict[str, object]:
    return json.loads(websocket.receive_text())


def test_voice_protocol_mock_pipeline_and_replay() -> None:
    with TestClient(app) as client:
        session = _session(client)
        path = f"/api/v1/sessions/{session['session_id']}/voice?token={session['session_token']}"
        with client.websocket_connect(path) as websocket:
            started = _json(websocket)
            assert started["type"] == "voice_session_started"
            utterance = str(uuid4())
            websocket.send_json({"type": "speech_start", "utterance_id": utterance})
            assert _json(websocket)["type"] == "voice_input_started"
            websocket.send_bytes(b"\0\0" * 3200)
            assert _json(websocket)["type"] == "voice_transcript_partial"
            websocket.send_json(
                {"type": "speech_end", "utterance_id": utterance, "scripted_transcript": "What is the refund policy?"}
            )
            kinds: list[str] = []
            for _ in range(100):
                message = websocket.receive()
                if message.get("text"):
                    event = json.loads(message["text"])
                    kinds.append(event["type"])
                    if event["type"] == "voice_response_completed":
                        break
            assert "voice_transcript_final" in kinds
            assert "token" in kinds
            assert "voice_response_started" in kinds
            assert "voice_audio_chunk" in kinds
            assert "voice_response_completed" in kinds
        last = len(store.events[UUID(session["session_id"])]) - 2
        with client.websocket_connect(f"{path}&after={last}") as websocket:
            replay = _json(websocket)
            assert replay["sequence"] > last


def test_barge_in_cancels_generation_and_records_playback() -> None:
    with TestClient(app) as client:
        session = _session(client)
        path = f"/api/v1/sessions/{session['session_id']}/voice?token={session['session_token']}"
        with client.websocket_connect(path) as websocket:
            _json(websocket)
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
            assert _json(websocket)["type"] == "voice_input_started"


class SlowSTT(MockSTT):
    async def transcribe(self, audio: bytes, scripted_text: str | None = None) -> str:
        await asyncio.sleep(1)
        return await super().transcribe(audio, scripted_text)


def test_barge_in_during_stt_cancels_superseded_transcript(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes, "providers", lambda settings: (SlowSTT(), MockTTS()))
    with TestClient(app) as client:
        session = _session(client)
        path = f"/api/v1/sessions/{session['session_id']}/voice?token={session['session_token']}"
        with client.websocket_connect(path) as websocket:
            _json(websocket)
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            _json(websocket)
            websocket.send_json({"type": "speech_end", "scripted_transcript": "superseded question"})
            assert _json(websocket)["type"] == "voice_input_stopped"
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            assert _json(websocket)["type"] == "voice_response_interrupted"
            assert _json(websocket)["type"] == "voice_input_started"
        messages = store.sessions[UUID(session["session_id"])].messages
        assert all(message.get("content") != "superseded question" for message in messages)


@pytest.mark.parametrize("cancel_at", ["step", "tool_start"])
def test_barge_in_during_thinking_or_tool_has_no_duplicate_action(cancel_at: str) -> None:
    with TestClient(app) as client:
        session = _session(client)
        path = f"/api/v1/sessions/{session['session_id']}/voice?token={session['session_token']}"
        before = len(store.actions)
        with client.websocket_connect(path) as websocket:
            _json(websocket)
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            _json(websocket)
            websocket.send_json({"type": "speech_end", "scripted_transcript": "What is the refund policy?"})
            for _ in range(40):
                raw = websocket.receive()
                if raw.get("text") and json.loads(raw["text"])["type"] == cancel_at:
                    break
            websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
            for _ in range(20):
                raw = websocket.receive()
                if raw.get("text") and json.loads(raw["text"])["type"] == "voice_response_interrupted":
                    break
        assert len(store.actions) == before


def test_chat_voice_chat_share_order_and_memory() -> None:
    with TestClient(app) as client:
        session = _session(client)
        headers = {"Authorization": f"Bearer {session['session_token']}"}
        client.post(
            f"/api/v1/sessions/{session['session_id']}/messages",
            headers=headers,
            json={"content": "What is the refund policy?"},
        )
        path = f"/api/v1/sessions/{session['session_id']}/voice?token={session['session_token']}"
        with client.websocket_connect(path) as websocket:
            _json(websocket)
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
