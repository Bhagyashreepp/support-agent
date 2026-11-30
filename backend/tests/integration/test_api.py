from uuid import UUID

from fastapi.testclient import TestClient

from app.main import app
from app.services.store import store


def _session(client: TestClient) -> tuple[dict[str, str], dict[str, str]]:
    created = client.post("/api/v1/sessions").json()
    return created, {"Authorization": f"Bearer {created['session_token']}"}


def _events(session_id: str):
    return store.events[UUID(session_id)]


def test_session_signed_token_and_demo_accounts() -> None:
    with TestClient(app) as client:
        created, headers = _session(client)
        assert created["session_token"].count(".") == 2
        assert client.get(f"/api/v1/sessions/{created['session_id']}", headers=headers).status_code == 200
        assert client.get(f"/api/v1/sessions/{created['session_id']}", headers={"Authorization": "Bearer bad"}).status_code == 401
        accounts = client.get("/api/v1/demo-accounts").json()["items"]
        assert len(accounts) == 8
        assert {item["contract_status"] for item in accounts} >= {
            "active",
            "expiring_soon",
            "expired",
            "cancelled",
            "in_dispute",
            "trial",
        }


def test_refund_full_chain_confirmation_and_replay() -> None:
    with TestClient(app) as client:
        created, headers = _session(client)
        posted = client.post(
            f"/api/v1/sessions/{created['session_id']}/messages",
            headers=headers,
            json={"content": "Refund my last invoice. email: priya.pro@example.test PIN: 333333"},
        )
        interaction_id = posted.json()["interaction_id"]
        events = _events(created["session_id"])
        tool_names = [event.payload["tool_name"] for event in events if event.type == "tool_result"]
        assert tool_names == ["verify_identity", "get_subscription_tier", "get_contract_status", "fetch_tier_docs"]
        confirmation = next(event for event in events if event.type == "confirmation_required")
        assert not any(event.type == "tool_result" and event.payload["tool_name"] == "execute_action" for event in events)
        assert events[-1].payload["status"] == "awaiting_confirmation"
        resumed = client.post(
            f"/api/v1/sessions/{created['session_id']}/interactions/{interaction_id}/confirmation",
            headers=headers,
            json={"confirmation_id": confirmation.payload["confirmation_id"], "decision": "confirm"},
        )
        assert resumed.status_code == 202
        assert any(event.type == "tool_result" and event.payload["tool_name"] == "execute_action" for event in events)
        assert events[-1].type == "done" and events[-1].payload["status"] == "completed"
        final_message = store.sessions[UUID(created["session_id"])].messages[-1]["content"]
        assert "Refund allowed: Pro, active contract, within 30-day window" in final_message
        assert all(len(event.payload["excerpt"].strip()) >= 80 for event in events if event.type == "citation")
        assert [event.sequence for event in events] == list(range(1, len(events) + 1))


def test_unverified_refund_is_blocked_before_account_tools() -> None:
    with TestClient(app) as client:
        created, headers = _session(client)
        client.post(
            f"/api/v1/sessions/{created['session_id']}/messages", headers=headers, json={"content": "Refund my last invoice"}
        )
        events = _events(created["session_id"])
        assert not [event for event in events if event.type == "tool_start"]
        assert events[-1].payload["status"] == "blocked"


def test_cancel_confirmation_makes_no_action() -> None:
    with TestClient(app) as client:
        created, headers = _session(client)
        posted = client.post(
            f"/api/v1/sessions/{created['session_id']}/messages",
            headers=headers,
            json={"content": "Cancel my subscription. customer id: cus_pro_active token: 333333"},
        ).json()
        events = _events(created["session_id"])
        confirmation = next(event for event in events if event.type == "confirmation_required")
        before = len(store.actions)
        client.post(
            f"/api/v1/sessions/{created['session_id']}/interactions/{posted['interaction_id']}/confirmation",
            headers=headers,
            json={"confirmation_id": confirmation.payload["confirmation_id"], "decision": "cancel"},
        )
        assert len(store.actions) == before
        assert any(event.type == "confirmation_resolved" and event.payload["decision"] == "cancelled" for event in events)


def test_cancel_endpoint() -> None:
    with TestClient(app) as client:
        created, headers = _session(client)
        interaction_id = "10000000-0000-4000-8000-000000000001"
        assert (
            client.post(
                f"/api/v1/sessions/{created['session_id']}/interactions/{interaction_id}/cancel", headers=headers
            ).status_code
            == 202
        )


def test_out_of_scope_emits_required_handoff() -> None:
    with TestClient(app) as client:
        created, headers = _session(client)
        client.post(
            f"/api/v1/sessions/{created['session_id']}/messages",
            headers=headers,
            json={"content": "Give me legal advice about suing a vendor"},
        )
        escalation = next(event for event in _events(created["session_id"]) if event.type == "escalation")
        assert set(escalation.payload["handoff_summary"]) == {"summary", "reason", "question", "retrieved_context"}


def test_admin_ingestion_requires_token() -> None:
    with TestClient(app) as client:
        assert client.post("/api/v1/admin/policies/ingest").status_code == 401
