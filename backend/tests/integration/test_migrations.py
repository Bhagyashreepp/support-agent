import asyncio
import os
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import command
from app.core.config import get_settings


@pytest.mark.asyncio
async def test_migrations_persist_on_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    database_url = os.environ.get("MIGRATION_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set MIGRATION_TEST_DATABASE_URL to a disposable pgvector database")

    monkeypatch.setenv("DATABASE_URL", database_url)
    backend_dir = Path(__file__).resolve().parents[2]
    config = Config(str(backend_dir / "alembic.ini"))
    config.set_main_option("script_location", str(backend_dir / "alembic"))
    get_settings.cache_clear()
    try:
        normalized_url = get_settings().database_url
        await asyncio.to_thread(command.upgrade, config, "head")
        expected_head = ScriptDirectory.from_config(config).get_current_head()
        engine = create_async_engine(normalized_url)
        try:
            async with engine.connect() as connection:
                assert await connection.scalar(text("SELECT version_num FROM alembic_version")) == expected_head
                assert await connection.scalar(text("SELECT to_regclass('pending_confirmations')")) is not None
        finally:
            await engine.dispose()
    finally:
        get_settings.cache_clear()
