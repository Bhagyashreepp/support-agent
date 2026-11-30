from fastapi.testclient import TestClient

from app.main import app


def test_trace_auth_pagination_detail_redaction_and_reconciliation() -> None:
    with TestClient(app) as client:
        created = client.post("/api/v1/sessions").json()
        session_id = created["session_id"]
        headers = {"Authorization": f"Bearer {created['session_token']}"}
        assert client.get(f"/api/v1/sessions/{session_id}/traces").status_code == 401
        assert client.get(f"/api/v1/sessions/{session_id}/traces", headers={"Authorization": "Bearer bad"}).status_code == 401

        interaction_ids = []
        for content in (
            "Refund my last invoice. email: priya.pro@example.test PIN: 333333 token abcdef-secret",
            "What is the refund policy?",
        ):
            response = client.post(f"/api/v1/sessions/{session_id}/messages", headers=headers, json={"content": content})
            interaction_ids.append(response.json()["interaction_id"])

        first = client.get(f"/api/v1/sessions/{session_id}/traces?offset=0&limit=1", headers=headers).json()
        second = client.get(f"/api/v1/sessions/{session_id}/traces?offset=1&limit=1", headers=headers).json()
        assert first["total"] == 2
        assert len(first["items"]) == len(second["items"]) == 1
        assert first["items"][0]["interaction_id"] != second["items"][0]["interaction_id"]

        detail_response = client.get(f"/api/v1/sessions/{session_id}/traces/{interaction_ids[0]}", headers=headers)
        assert detail_response.status_code == 200
        detail = detail_response.json()
        serialized = detail_response.text
        assert "priya.pro@example.test" not in serialized
        assert "333333" not in serialized
        assert "abcdef-secret" not in serialized
        assert detail["system_prompt"]
        assert detail["retrieved_chunks"]
        assert detail["tool_calls"]
        assert "confidence" in detail["guardrails"]
        assert detail["totals"]["input_tokens"] == sum(item["input_tokens"] for item in detail["llm_calls"])
        assert detail["totals"]["output_tokens"] == sum(item["output_tokens"] for item in detail["llm_calls"])

        all_items = client.get(f"/api/v1/sessions/{session_id}/traces?limit=100", headers=headers).json()
        assert all_items["session_totals"]["input_tokens"] == sum(item["totals"]["input_tokens"] for item in all_items["items"])
        assert all_items["session_totals"]["output_tokens"] == sum(item["totals"]["output_tokens"] for item in all_items["items"])
        assert float(all_items["session_totals"]["estimated_cost_usd"]) == sum(
            float(item["totals"]["estimated_cost_usd"]) for item in all_items["items"]
        )
