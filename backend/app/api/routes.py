import asyncio
import secrets
import time
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, WebSocket
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.agent.state_machine import AgentRunner
from app.core.config import Settings, get_settings
from app.data.customers import public_demo_accounts
from app.rag.ingest import ingest
from app.rag.service import RAGService
from app.services.store import store
from app.services.voice import VoiceConnection, providers

router = APIRouter(prefix="/api/v1")


class MessageInput(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    channel: str = "chat"


class ConfirmationInput(BaseModel):
    confirmation_id: UUID
    decision: str = Field(pattern="^(confirm|cancel)$")


class ChaosInput(BaseModel):
    session_id: UUID
    mode: str = Field(
        pattern="^(llm_timeout|llm_rate_limit|tool_failure|vector_db_down|stt_failure|tts_failure|slow_response|reset_all)$"
    )
    enabled: bool = True
    tool: str | None = Field(
        default=None,
        pattern="^(verify_identity|get_subscription_tier|get_contract_status|fetch_tier_docs|execute_action)$",
    )


def bearer(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing session token")
    return authorization.removeprefix("Bearer ")


@router.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(request: Request, settings: Settings = Depends(get_settings)) -> JSONResponse:
    checks: dict[str, object] = {"provider": settings.mock_llm or bool(settings.openai_api_key), "mock_llm": settings.mock_llm}
    try:
        checks.update(await request.app.state.database.readiness())
    except Exception:
        checks.update({"database": False, "vector_extension": False})
    is_ready = all(value for key, value in checks.items() if key != "mock_llm")
    return JSONResponse({"status": "ready" if is_ready else "not_ready", "checks": checks}, status_code=200 if is_ready else 503)


@router.post("/sessions", status_code=201)
async def create_session(settings: Settings = Depends(get_settings)) -> dict[str, object]:
    session = await store.create_session(settings.session_ttl_days, settings.session_secret)
    for upstream in ("llm", "embeddings", "vector_db", "stt", "tts", "tools"):
        store.breaker(session.id, upstream, settings.circuit_failure_threshold, settings.circuit_recovery_seconds)
    return {"session_id": session.id, "session_token": session.token, "expires_at": session.expires_at}


@router.post("/chaos")
async def chaos(
    body: ChaosInput,
    authorization: str | None = Header(None),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    if not settings.demo_chaos_enabled:
        raise HTTPException(404, "Not found")
    store.authorize(body.session_id, bearer(authorization))
    state = store.chaos[body.session_id]
    if body.mode == "reset_all":
        state.modes.clear()
        state.tool = None
        for breaker in store.breakers[body.session_id].values():
            breaker.success()
    elif body.enabled:
        state.modes.add(body.mode)
        if body.mode == "tool_failure":
            state.tool = body.tool
    else:
        state.modes.discard(body.mode)
        if body.mode == "tool_failure":
            state.tool = None
    return {
        "modes": sorted(state.modes),
        "tool": state.tool,
        "breakers": store.breaker_snapshots(body.session_id),
    }


@router.get("/sessions/{session_id}")
async def get_session(session_id: UUID, authorization: str | None = Header(None)) -> dict[str, object]:
    session = store.authorize(session_id, bearer(authorization))
    safe_facts = {key: value for key, value in session.facts.items() if key != "verification_token"}
    return {
        "session_id": session.id,
        "messages": session.messages,
        "facts": safe_facts,
        "summary": session.summary,
        "expires_at": session.expires_at,
        "last_sequence": len(store.events[session_id]),
        "pending_confirmations": [
            {
                "confirmation_id": str(item.confirmation_id),
                "interaction_id": str(item.interaction_id),
                "action": item.action,
                "expires_at": item.expires_at,
            }
            for item in store.pending.values()
            if item.session_id == session_id
        ],
    }


@router.get("/demo-accounts")
async def demo_accounts() -> dict[str, object]:
    return {"items": public_demo_accounts()}


@router.delete("/sessions/{session_id}", status_code=204)
async def delete_session(session_id: UUID, authorization: str | None = Header(None)) -> None:
    store.authorize(session_id, bearer(authorization))
    store.sessions.pop(session_id, None)
    store.events.pop(session_id, None)
    store.traces.pop(session_id, None)
    store.chaos.pop(session_id, None)
    store.breakers.pop(session_id, None)


@router.post("/sessions/{session_id}/messages", status_code=202)
async def message(
    session_id: UUID,
    body: MessageInput,
    background: BackgroundTasks,
    authorization: str | None = Header(None),
    settings: Settings = Depends(get_settings),
) -> dict[str, UUID]:
    session = store.authorize(session_id, bearer(authorization))
    interaction_id = uuid4()
    session.messages.append({"id": str(uuid4()), "role": "user", "channel": body.channel, "content": body.content})
    store.summarize_if_needed(session_id, settings.summary_threshold_messages)
    runner = AgentRunner(store, settings)
    background.add_task(runner.run, session_id, interaction_id, body.content, body.channel)
    return {"interaction_id": interaction_id}


@router.get("/sessions/{session_id}/events")
async def events(request: Request, session_id: UUID, token: str = Query(), after: int = Query(0, ge=0)) -> StreamingResponse:
    store.authorize(session_id, token)
    last_id = request.headers.get("last-event-id")
    cursor = int(last_id) if last_id and last_id.isdigit() else after

    async def generate():
        async for event in store.stream_events(session_id, cursor):
            if await request.is_disconnected():
                break
            if event is None:
                yield ": keepalive\n\n"
            else:
                yield f"id: {event.sequence}\nevent: {event.type}\ndata: {event.model_dump_json()}\n\n"

    return StreamingResponse(
        generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@router.post("/sessions/{session_id}/interactions/{interaction_id}/cancel", status_code=202)
async def cancel(session_id: UUID, interaction_id: UUID, authorization: str | None = Header(None)) -> dict[str, str]:
    store.authorize(session_id, bearer(authorization))
    store.cancelled.add(interaction_id)
    return {"status": "cancelling"}


@router.post("/sessions/{session_id}/interactions/{interaction_id}/confirmation", status_code=202)
async def confirmation(
    session_id: UUID,
    interaction_id: UUID,
    body: ConfirmationInput,
    background: BackgroundTasks,
    authorization: str | None = Header(None),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    store.authorize(session_id, bearer(authorization))
    pending = store.pending.get(body.confirmation_id)
    if not pending or pending.session_id != session_id or pending.interaction_id != interaction_id:
        raise HTTPException(404, "Pending confirmation not found")
    if pending.expires_at.timestamp() < time.time():
        store.pending.pop(body.confirmation_id, None)
        raise HTTPException(410, "Confirmation expired")
    background.add_task(AgentRunner(store, settings).resume, body.confirmation_id, body.decision == "confirm")
    return {"status": "resuming"}


@router.get("/sessions/{session_id}/traces")
async def traces(
    session_id: UUID,
    authorization: str | None = Header(None),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> dict[str, object]:
    store.authorize(session_id, bearer(authorization))
    items, total = store.trace_page(session_id, offset, limit)
    summaries = [
        {
            "interaction_id": item.interaction_id,
            "channel": item.channel,
            "created_at": item.created_at,
            "updated_at": item.updated_at,
            "status": item.status,
            "final_answer": item.final_answer[:160],
            "metrics": item.metrics,
            "totals": item.totals(),
            "price_table": item.price_table,
            "breakers": store.breaker_snapshots(session_id),
        }
        for item in items
    ]
    totals = {
        "input_tokens": sum(int(item.totals()["input_tokens"]) for item in store.traces[session_id].values()),
        "output_tokens": sum(int(item.totals()["output_tokens"]) for item in store.traces[session_id].values()),
        "estimated_cost_usd": sum(item.totals()["estimated_cost_usd"] for item in store.traces[session_id].values()),
    }
    return {
        "items": summaries,
        "total": total,
        "offset": offset,
        "limit": limit,
        "session_totals": totals,
        "breakers": store.breaker_snapshots(session_id),
        "chaos": {"modes": sorted(store.chaos[session_id].modes), "tool": store.chaos[session_id].tool},
    }


@router.get("/sessions/{session_id}/traces/{interaction_id}")
async def trace_detail(session_id: UUID, interaction_id: UUID, authorization: str | None = Header(None)) -> dict[str, object]:
    store.authorize(session_id, bearer(authorization))
    item = store.get_trace(session_id, interaction_id)
    if item is None:
        raise HTTPException(404, "Interaction trace not found")
    return {**item.model_dump(), "totals": item.totals(), "breakers": store.breaker_snapshots(session_id)}


@router.get("/policies")
async def policies() -> list[dict[str, object]]:
    return [
        {
            "policy_id": chunk.policy_id,
            "chunk_id": chunk.chunk_id,
            "title": chunk.title,
            "tier": chunk.tier,
            "source": chunk.source,
            "section": chunk.section_path,
        }
        for chunk in RAGService().chunks
    ]


@router.post("/admin/policies/ingest")
async def ingest_policies(
    x_admin_token: str | None = Header(None), settings: Settings = Depends(get_settings)
) -> dict[str, object]:
    if not x_admin_token or not secrets.compare_digest(x_admin_token, settings.admin_token):
        raise HTTPException(401, "Invalid admin token")
    return await ingest(settings, persist_database=True)


@router.websocket("/sessions/{session_id}/voice")
async def voice(
    websocket: WebSocket,
    session_id: UUID,
    settings: Settings = Depends(get_settings),
) -> None:
    await websocket.accept()
    try:
        packet = await asyncio.wait_for(websocket.receive_json(), settings.voice_auth_timeout_seconds)
        if packet.get("type") != "auth" or not isinstance(packet.get("token"), str):
            raise PermissionError
        store.authorize(session_id, packet["token"])
        after = max(0, int(packet.get("after", 0)))
    except (PermissionError, TimeoutError, ValueError, TypeError):
        await websocket.close(code=4401)
        return
    stt, tts = providers(settings)
    await VoiceConnection(websocket, session_id, settings, store, stt, tts).run(after, accepted=True)
