from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.core.config import Settings


class Database:
    def __init__(self, settings: Settings) -> None:
        self.engine: AsyncEngine = create_async_engine(
            settings.database_url, pool_pre_ping=True, pool_size=settings.db_pool_size
        )
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    async def readiness(self) -> dict[str, bool]:
        async with self.engine.connect() as connection:
            db_ok = bool(await connection.scalar(text("SELECT true")))
            vector_ok = bool(
                await connection.scalar(text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')"))
            )
        return {"database": db_ok, "vector_extension": vector_ok}

    async def close(self) -> None:
        await self.engine.dispose()
