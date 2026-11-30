import argparse
import asyncio
import json
from uuid import uuid4

from app.agent.state_machine import AgentRunner
from app.core.config import Settings
from app.services.store import MemoryStore


async def demonstrate(question: str, confirm: bool) -> None:
    settings = Settings(mock_llm=True)
    store = MemoryStore()
    session = await store.create_session(settings.session_ttl_days, settings.session_secret)
    interaction_id = uuid4()
    session.messages.append({"id": str(uuid4()), "role": "user", "channel": "chat", "content": question})
    runner = AgentRunner(store, settings)
    await runner.run(session.id, interaction_id, question)
    pending = next((item for item in store.pending.values() if item.interaction_id == interaction_id), None)
    if pending and confirm:
        await runner.resume(pending.confirmation_id, True)
    async for event in store.stream_events(session.id, live=False):
        if event is not None:
            print(json.dumps(event.model_dump(mode="json"), default=str, separators=(",", ":")))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the deterministic Phase 3 agent and print its event stream.")
    parser.add_argument("prompt")
    parser.add_argument("--no-confirm", action="store_true", help="Leave destructive actions awaiting confirmation")
    args = parser.parse_args()
    asyncio.run(demonstrate(args.prompt, not args.no_confirm))


if __name__ == "__main__":
    main()
