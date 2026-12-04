import json
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import app
from app.services.store import store


def chaos_settings() -> Settings:
    return Settings(
        demo_chaos_enabled=True,
        upstream_backoff_seconds=0,
        chaos_slow_response_seconds=0,
        tool_latency_ms_min=0,
        tool_latency_ms_max=0,
    )


def _session(client: TestClient) -> tuple[dict[str, str], dict[str, str]]:
    created = client.post("/api/v1/sessions").json()
    return created, {"Authorization": f"Bearer {created['session_token']}"}


def test_chaos_endpoint_is_hidden_when_disabled() -> None:
    app.dependency_overrides.pop(get_settings, None)
    with TestClient(app) as client:
        created, headers = _session(client)
        response = client.post(
            "/api/v1/chaos",
            headers=headers,
            json={"session_id": created["session_id"], "mode": "llm_timeout"},
        )
        assert response.status_code == 404


@pytest.mark.parametrize(
    "mode,content,tool",
    [
        ("llm_timeout", "What is the refund policy?", None),
        ("llm_rate_limit", "What is the refund policy?", None),
        ("vector_db_down", "What is the refund policy?", None),
        ("tool_failure", "What is your data privacy policy?", "fetch_tier_docs"),
        ("slow_response", "What is the refund policy?", None),
    ],
)
def test_chat_chaos_has_visible_fallback_marked_span_and_terminal_done(
    mode: str, content: str, tool: str | None
) -> None:
    app.dependency_overrides[get_settings] = chaos_settings
    try:
        with TestClient(app) as client:
            created, headers = _session(client)
            payload = {"session_id": created["session_id"], "mode": mode}
            if tool:
                payload["tool"] = tool
            assert client.post("/api/v1/chaos", headers=headers, json=payload).status_code == 200
            client.post(
                f"/api/v1/sessions/{created['session_id']}/messages",
                headers=headers,
                json={"content": content},
            )
            events = store.events[UUID(created["session_id"])]
            assert events[-1].type == "done"
            if mode != "slow_response":
                assert any(event.type == "escalation" for event in events)
            assert any(
                event.type == "trace"
                and event.payload.get("span") == "upstream_resilience"
                and mode in event.payload.get("attributes", {}).get("chaos", [])
                for event in events
            )
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_tool_failure_does_not_duplicate_action_and_reset_is_session_scoped() -> None:
    app.dependency_overrides[get_settings] = chaos_settings
    try:
        with TestClient(app) as client:
            first, headers = _session(client)
            second, second_headers = _session(client)
            before = len(store.actions)
            client.post(
                "/api/v1/chaos",
                headers=headers,
                json={
                    "session_id": first["session_id"],
                    "mode": "tool_failure",
                    "tool": "execute_action",
                },
            )
            assert not store.chaos[UUID(second["session_id"])].modes
            client.post(
                f"/api/v1/sessions/{first['session_id']}/messages",
                headers=headers,
                json={"content": "Give me legal advice"},
            )
            assert len(store.actions) == before
            reset = client.post(
                "/api/v1/chaos",
                headers=headers,
                json={"session_id": first["session_id"], "mode": "reset_all"},
            ).json()
            assert reset["modes"] == []
            assert client.get(f"/api/v1/sessions/{second['session_id']}", headers=second_headers).status_code == 200
    finally:
        app.dependency_overrides.pop(get_settings, None)


@pytest.mark.parametrize("mode,expected_upstream", [("stt_failure", "stt"), ("tts_failure", "tts")])
def test_voice_chaos_falls_back_and_ends_with_done(mode: str, expected_upstream: str) -> None:
    app.dependency_overrides[get_settings] = chaos_settings
    try:
        with TestClient(app) as client:
            created, headers = _session(client)
            session_id = UUID(created["session_id"])
            client.post(
                "/api/v1/chaos",
                headers=headers,
                json={"session_id": created["session_id"], "mode": mode},
            )
            with client.websocket_connect(f"/api/v1/sessions/{created['session_id']}/voice") as websocket:
                websocket.send_json({"type": "auth", "token": created["session_token"]})
                websocket.receive_text()
                websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
                websocket.receive_text()
                websocket.send_json({"type": "speech_end", "scripted_transcript": "What is your data privacy policy?"})
                saw_error = False
                for _ in range(150):
                    packet = websocket.receive()
                    if not packet.get("text"):
                        continue
                    event = json.loads(packet["text"])
                    if event["type"] == "voice_error":
                        saw_error = True
                        break
                assert saw_error
                if mode == "stt_failure":
                    websocket.send_json({"type": "speech_start", "utterance_id": str(uuid4())})
                    websocket.send_json({"type": "speech_end", "browser_transcript": "What is the refund policy?"})
                    for _ in range(20):
                        event = json.loads(websocket.receive_text())
                        if event["type"] == "voice_transcript_final":
                            assert event["payload"]["text"] == "What is the refund policy?"
                            break
                    else:
                        pytest.fail("Browser transcript was not accepted during the server STT failure")
            events = store.events[session_id]
            marked = [
                event
                for event in events
                if event.type == "trace"
                and event.payload.get("span") == "upstream_resilience"
                and event.payload.get("attributes", {}).get("upstream") == expected_upstream
            ]
            assert marked
            interaction_id = marked[-1].interaction_id
            assert any(event.type == "done" and event.interaction_id == interaction_id for event in events)
    finally:
        app.dependency_overrides.pop(get_settings, None)
