import asyncio
from dataclasses import dataclass
from typing import Any


class ToolFailure(RuntimeError):
    pass


@dataclass
class MockTools:
    failure_mode: str = ""

    async def call(self, name: str, arguments: dict[str, Any], actions: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(0.04)
        if self.failure_mode == f"tool_{name}":
            raise ToolFailure(f"Injected {name} failure")
        if name == "verify_identity":
            return {"verified": True, "customer_id": "cus_demo_42"}
        if name == "get_subscription":
            return {"tier": arguments.get("tier", "Pro"), "status": "active"}
        if name == "get_contract":
            return {"status": "active", "credit_terms": "standard"}
        if name == "get_tier_docs":
            return {"tier": arguments.get("tier", "Pro"), "document": "active support policy"}
        if name == "issue_service_credit":
            key = str(arguments["idempotency_key"])
            if key not in actions:
                actions[key] = {"action_id": f"credit_{len(actions) + 1}", "status": "simulated"}
            return actions[key]
        raise ToolFailure("Unknown tool")

