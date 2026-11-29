import time

from fastapi.testclient import TestClient

from app.main import app
from app.services.store import store


def test_session_and_health() -> None:
    with TestClient(app) as client:
        assert client.get("/api/v1/health/live").json() == {"status": "ok"}
        created = client.post("/api/v1/sessions").json()
        response = client.get(
            f"/api/v1/sessions/{created['session_id']}", headers={"Authorization": f"Bearer {created['session_token']}"}
        )
        assert response.status_code == 200


def test_service_credit_runs_full_tool_chain() -> None:
    with TestClient(app) as client:
        created = client.post("/api/v1/sessions").json()
        headers = {"Authorization": f"Bearer {created['session_token']}"}
        response = client.post(
            f"/api/v1/sessions/{created['session_id']}/messages",
            headers=headers,
            json={"content": "Can I get a service credit for a three-hour outage?"},
        )
        assert response.status_code == 202
        time.sleep(0.5)
        session_id = next(key for key in store.events if str(key) == created["session_id"])
        tools = [event.payload["tool_name"] for event in store.events[session_id] if event.type == "tool_result"]
        assert tools == [
            "verify_identity",
            "get_subscription",
            "get_contract",
            "get_tier_docs",
            "issue_service_credit",
        ]
        assert store.events[session_id][-1].payload["status"] == "completed"


def test_out_of_scope_emits_structured_handoff() -> None:
    with TestClient(app) as client:
        created = client.post("/api/v1/sessions").json()
        client.post(
            f"/api/v1/sessions/{created['session_id']}/messages",
            headers={"Authorization": f"Bearer {created['session_token']}"},
            json={"content": "Give me legal advice about suing a vendor"},
        )
        time.sleep(0.1)
        session_id = next(key for key in store.events if str(key) == created["session_id"])
        escalation = next(event for event in store.events[session_id] if event.type == "escalation")
        assert escalation.payload["reason_code"] == "OUT_OF_SCOPE"
        assert set(escalation.payload["handoff_summary"]) == {
            "summary",
            "reason_code",
            "question",
            "retrieved_context",
        }


def test_admin_ingestion_requires_token() -> None:
    with TestClient(app) as client:
        assert client.post("/api/v1/admin/policies/ingest").status_code == 401
