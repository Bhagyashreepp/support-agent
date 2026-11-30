import asyncio
import hashlib
import re
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from uuid import uuid4

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import Settings


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request_id = request.headers.get("x-request-id", str(uuid4()))[:128]
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["x-request-id"] = request_id
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Single-process scaffold; use a shared store for multi-instance deployments."""

    def __init__(self, app: object, settings: Settings) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self.settings = settings
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = asyncio.Lock()

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.url.path.startswith("/api/v1/health"):
            return await call_next(request)
        session_match = re.search(r"/sessions/([0-9a-fA-F-]{36})(?:/|$)", request.url.path)
        authorization = request.headers.get("authorization", "")
        session = session_match.group(1) if session_match else ""
        if authorization.startswith("Bearer "):
            # Never retain bearer credentials in the rate-limit store.
            session = hashlib.sha256(authorization.encode()).hexdigest()[:32]
        host = request.client.host if request.client else "unknown"
        keys = [(f"ip:{host}", self.settings.rate_limit_per_ip)]
        if session:
            keys.append((f"session:{session[:128]}", self.settings.rate_limit_per_session))
        now = time.monotonic()
        async with self.lock:
            for key, limit in keys:
                bucket = self.hits[key]
                while bucket and bucket[0] <= now - 60:
                    bucket.popleft()
                if len(bucket) >= limit:
                    return JSONResponse(
                        {"error": {"code": "rate_limited", "message": "Too many requests"}},
                        status_code=429,
                        headers={"Retry-After": "60"},
                    )
            for key, _ in keys:
                self.hits[key].append(now)
        return await call_next(request)
