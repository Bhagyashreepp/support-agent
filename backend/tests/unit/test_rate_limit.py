from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.middleware import RateLimitMiddleware


def test_rate_limit_uses_bearer_identity_and_returns_retry_after() -> None:
    app = FastAPI()
    app.add_middleware(
        RateLimitMiddleware,
        settings=Settings(rate_limit_per_ip=10, rate_limit_per_session=1),
    )

    @app.get("/api/v1/sessions/00000000-0000-4000-8000-000000000001")
    async def endpoint() -> dict[str, bool]:
        return {"ok": True}

    with TestClient(app) as client:
        headers = {"Authorization": "Bearer private-token"}
        assert client.get("/api/v1/sessions/00000000-0000-4000-8000-000000000001", headers=headers).status_code == 200
        limited = client.get("/api/v1/sessions/00000000-0000-4000-8000-000000000001", headers=headers)
        assert limited.status_code == 429
        assert limited.headers["Retry-After"] == "60"
