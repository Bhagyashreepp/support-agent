from functools import lru_cache
from pathlib import Path

from pydantic import Field, computed_field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    app_name: str = "Acme Cloud Support"
    environment: str = "development"
    log_level: str = "INFO"
    mock_llm: bool = True
    demo_chaos_enabled: bool = False
    failure_mode: str = ""
    openai_api_key: str = ""
    openai_chat_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    openai_stt_model: str = "gpt-4o-mini-transcribe"
    openai_tts_model: str = "gpt-4o-mini-tts"
    openai_tts_voice: str = "alloy"
    voice_provider: str = "auto"
    voice_max_frame_bytes: int = Field(default=64_000, ge=320, le=1_000_000)
    voice_max_utterance_bytes: int = Field(default=3_840_000, ge=32_000, le=20_000_000)
    voice_max_utterance_seconds: float = Field(default=120.0, ge=1, le=600)
    voice_idle_timeout_seconds: float = Field(default=45.0, ge=2, le=600)
    voice_auth_timeout_seconds: float = Field(default=5.0, ge=1, le=30)
    voice_rate_limit_per_minute: int = Field(default=600, ge=10, le=10_000)
    voice_heartbeat_seconds: float = Field(default=15.0, ge=2, le=60)
    database_url: str = "postgresql+asyncpg://support:support@localhost:5432/support"
    db_pool_size: int = Field(default=5, ge=1, le=50)
    session_secret: str = "local-development-secret-at-least-32-characters"
    session_ttl_days: int = Field(default=7, ge=1, le=90)
    cors_origins_raw: str = "http://localhost:3000"
    admin_token: str = "local-admin-token"
    rate_limit_per_ip: int = Field(default=120, ge=1)
    rate_limit_per_session: int = Field(default=60, ge=1)
    rag_confidence_threshold: float = Field(default=0.55, ge=0, le=1)
    rag_out_of_scope_threshold: float = Field(default=0.28, ge=0, le=1)
    rag_chunk_size: int = Field(default=500, ge=100, le=2000)
    rag_chunk_overlap: int = Field(default=100, ge=0, le=500)
    rag_top_k: int = Field(default=5, ge=1, le=20)
    rag_reranker_enabled: bool = False
    rag_force_low_confidence: bool = False
    policy_source_dir: Path = Path("../policies/source")
    policy_manifest_path: Path = Path("../policies/manifest.json")
    mock_index_path: Path = Path(".rag-index.json")
    price_table_path: Path = Path("deploy/prices.json")
    summary_threshold_messages: int = Field(default=20, ge=2)
    agent_max_steps: int = Field(default=48, ge=5, le=200)
    agent_max_node_visits: int = Field(default=12, ge=1, le=50)
    agent_deadline_seconds: float = Field(default=30.0, gt=0, le=300)
    tool_latency_ms_min: int = Field(default=400, ge=0, le=10_000)
    tool_latency_ms_max: int = Field(default=900, ge=0, le=10_000)
    upstream_timeout_seconds: float = Field(default=8.0, gt=0, le=60)
    upstream_max_attempts: int = Field(default=3, ge=1, le=5)
    upstream_backoff_seconds: float = Field(default=0.1, ge=0, le=5)
    circuit_failure_threshold: int = Field(default=2, ge=1, le=10)
    circuit_recovery_seconds: float = Field(default=5.0, ge=0, le=300)
    chaos_slow_response_seconds: float = Field(default=1.5, ge=0, le=15)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        if not value.startswith(("postgresql+asyncpg://", "postgresql://")):
            raise ValueError("DATABASE_URL must be a PostgreSQL URL (prefer postgresql+asyncpg://)")
        return value.replace("postgresql://", "postgresql+asyncpg://", 1)

    @model_validator(mode="after")
    def validate_provider_credentials(self) -> "Settings":
        if not self.mock_llm and not self.openai_api_key:
            raise ValueError("OPENAI_API_KEY is required when MOCK_LLM=false")
        if self.environment != "development":
            if len(self.session_secret) < 32 or self.session_secret.startswith("local-"):
                raise ValueError("SESSION_SECRET must be a non-default value of at least 32 characters outside development")
            if len(self.admin_token) < 32 or self.admin_token.startswith("local-"):
                raise ValueError("ADMIN_TOKEN must be a non-default value of at least 32 characters outside development")
            if self.demo_chaos_enabled:
                raise ValueError("DEMO_CHAOS_ENABLED must be false outside development")
            if "*" in self.cors_origins:
                raise ValueError("CORS_ORIGINS_RAW must use exact origins outside development")
        if self.tool_latency_ms_max < self.tool_latency_ms_min:
            raise ValueError("TOOL_LATENCY_MS_MAX must be greater than or equal to TOOL_LATENCY_MS_MIN")
        return self

    @computed_field
    @property
    def cors_origins(self) -> list[str]:
        origins = [item.strip() for item in self.cors_origins_raw.split(",") if item.strip()]
        if not origins:
            raise ValueError("CORS_ORIGINS_RAW must include at least one origin")
        return origins


@lru_cache
def get_settings() -> Settings:
    return Settings()
