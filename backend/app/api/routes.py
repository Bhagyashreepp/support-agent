import json
import secrets
import time
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.agent.state_machine import AgentRunner
from app.core.config import Settings, get_settings
from app.data.customers import public_demo_accounts
from app.providers.mock import MockSTT, MockTTS
from app.rag.ingest import ingest
from app.rag.service import RAGService
from app.services.store import store

router = APIRouter(prefix="/api/v1")


class MessageInput(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    channel: str = "chat"


class ConfirmationInput(BaseModel):
    confirmation_id: UUID
    decision: str = Field(pattern="^(confirm|cancel)$")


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
    return {"session_id": session.id, "session_token": session.token, "expires_at": session.expires_at}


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
async def traces(session_id: UUID, authorization: str | None = Header(None)) -> dict[str, object]:
    store.authorize(session_id, bearer(authorization))
    return {"items": [event.model_dump() for event in store.events[session_id] if event.type == "trace"]}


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
async def voice(websocket: WebSocket, session_id: UUID, token: str = Query(), settings: Settings = Depends(get_settings)) -> None:
    try:
        store.authorize(session_id, token)
    except PermissionError:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    interaction_id = uuid4()
    voice_id = uuid4()
    await websocket.send_json(
        {
            "type": "voice_session_started",
            "payload": {"voice_session_id": str(voice_id), "format": "pcm_s16le", "sample_rate": 16000},
        }
    )
    audio = bytearray()
    try:
        while True:
            packet = await websocket.receive()
            if packet.get("bytes"):
                audio.extend(packet["bytes"])
                continue
            data = json.loads(packet.get("text", "{}"))
            if data.get("type") == "interrupt":
                store.cancelled.add(interaction_id)
                await websocket.send_json(
                    {
                        "type": "voice_response_interrupted",
                        "payload": {
                            "message_id": data.get("message_id", "active"),
                            "reason": "user_speech",
                            "played_through_ms": 0,
                        },
                    }
                )
            if data.get("type") == "stop_utterance":
                transcript = await MockSTT().transcribe(bytes(audio))
                interaction_id = uuid4()
                event_cursor = len(store.events[session_id])
                await websocket.send_json(
                    {
                        "type": "voice_transcript_final",
                        "payload": {
                            "utterance_id": data.get("utterance_id", str(uuid4())),
                            "message_id": str(uuid4()),
                            "text": transcript,
                        },
                    }
                )
                await AgentRunner(store, settings).run(session_id, interaction_id, transcript, "voice")
                async for event in store.stream_events(session_id, event_cursor, live=False):
                    if event is not None:
                        await websocket.send_json(event.model_dump(mode="json"))
                response = store.sessions[session_id].messages[-1]["content"]
                await websocket.send_json(
                    {
                        "type": "voice_response_started",
                        "payload": {"message_id": str(uuid4()), "format": "pcm_s16le", "sample_rate": 16000},
                    }
                )
                async for chunk in MockTTS().synthesize(response):
                    await websocket.send_bytes(chunk)
                await websocket.send_json({"type": "voice_response_completed", "payload": {"duration_ms": 1000}})
                audio.clear()
    except WebSocketDisconnect:
        store.cancelled.add(interaction_id)
