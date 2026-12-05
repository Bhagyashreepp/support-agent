import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from app.core.config import Settings
from app.rag.ingest import build_index


def pytest_configure(config: pytest.Config) -> None:
    repository = Path(__file__).resolve().parents[2]
    temporary_index = TemporaryDirectory(prefix="support-agent-tests-")
    config.add_cleanup(temporary_index.cleanup)
    environment = pytest.MonkeyPatch()
    config.add_cleanup(environment.undo)
    environment.setenv("TOOL_LATENCY_MS_MIN", "0")
    environment.setenv("TOOL_LATENCY_MS_MAX", "0")
    environment.setenv("DEMO_CHAOS_ENABLED", "false")
    environment.setenv("MOCK_LLM", "true")
    environment.setenv("POLICY_SOURCE_DIR", str(repository / "policies/source"))
    environment.setenv("POLICY_MANIFEST_PATH", str(repository / "policies/manifest.json"))
    environment.setenv("PRICE_TABLE_PATH", str(repository / "deploy/prices.json"))
    environment.setenv("MOCK_INDEX_PATH", str(Path(temporary_index.name) / "index.json"))
    asyncio.run(build_index(Settings()))
