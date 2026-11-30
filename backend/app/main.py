from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.core.config import get_settings
from app.core.database import Database
from app.core.logging import configure_logging
from app.core.middleware import RateLimitMiddleware, RequestContextMiddleware

settings = get_settings()
configure_logging(settings.log_level)


@asynccontextmanager
async def lifespan(application: FastAPI):
    application.state.database = Database(settings)
    yield
    await application.state.database.close()


app = FastAPI(title="Acme Cloud Support API", version="1.0.0", lifespan=lifespan)


@app.exception_handler(PermissionError)
async def permission_error_handler(_request, _exc: PermissionError) -> JSONResponse:
    return JSONResponse({"detail": "Invalid or expired session"}, status_code=401)


app.add_middleware(RequestContextMiddleware)
app.add_middleware(RateLimitMiddleware, settings=settings)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "Last-Event-ID"],
)
app.include_router(router)
