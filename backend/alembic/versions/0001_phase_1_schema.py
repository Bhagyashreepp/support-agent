"""Phase 1 durable schema."""

from alembic import op

revision = "0001_phase_1"
down_revision = None
branch_labels = None
depends_on = None

TABLES_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE TABLE customers (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), customer_id text NOT NULL UNIQUE, email text NOT NULL UNIQUE, tier text NOT NULL, contract_status text NOT NULL, verification_token_hash text NOT NULL, profile jsonb NOT NULL DEFAULT '{}', created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE sessions (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), customer_id uuid REFERENCES customers(id), token_hash text NOT NULL, status text NOT NULL DEFAULT 'active', last_sequence bigint NOT NULL DEFAULT 0, created_at timestamptz NOT NULL DEFAULT now(), expires_at timestamptz NOT NULL);
CREATE TABLE interactions (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), session_id uuid NOT NULL REFERENCES sessions(id) ON DELETE CASCADE, state text NOT NULL, outcome text, confidence real, verification_status text, escalation_reason text, latency_ms integer, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE messages (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), session_id uuid NOT NULL REFERENCES sessions(id) ON DELETE CASCADE, interaction_id uuid REFERENCES interactions(id), role text NOT NULL, channel text NOT NULL, content text NOT NULL, status text NOT NULL DEFAULT 'final', provider_metadata jsonb NOT NULL DEFAULT '{}', created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE session_facts (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), session_id uuid NOT NULL REFERENCES sessions(id) ON DELETE CASCADE, fact_key text NOT NULL, fact_value jsonb NOT NULL, source text NOT NULL, confidence real NOT NULL, expires_at timestamptz, superseded_at timestamptz, UNIQUE(session_id, fact_key));
CREATE TABLE support_policies (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), external_key text NOT NULL, title text NOT NULL, source_path text NOT NULL, tier_scope text[] NOT NULL DEFAULT '{}', category text NOT NULL, effective_at timestamptz, version text NOT NULL, checksum text NOT NULL, active boolean NOT NULL DEFAULT true, metadata jsonb NOT NULL DEFAULT '{}', UNIQUE(external_key, version));
CREATE TABLE policy_chunks (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), policy_id uuid NOT NULL REFERENCES support_policies(id) ON DELETE CASCADE, chunk_index integer NOT NULL, text text NOT NULL, section_path text NOT NULL, token_count integer NOT NULL, embedding vector(1536), metadata jsonb NOT NULL DEFAULT '{}', UNIQUE(policy_id, chunk_index));
CREATE INDEX policy_chunks_embedding_idx ON policy_chunks USING hnsw (embedding vector_cosine_ops);
CREATE TABLE idempotency_keys (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), scope text NOT NULL, key text NOT NULL, request_hash text NOT NULL, response jsonb, status text NOT NULL DEFAULT 'processing', expires_at timestamptz NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(scope, key));
CREATE TABLE tool_executions (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), interaction_id uuid NOT NULL REFERENCES interactions(id) ON DELETE CASCADE, idempotency_key_id uuid REFERENCES idempotency_keys(id), tool_name text NOT NULL, redacted_input jsonb NOT NULL DEFAULT '{}', redacted_output jsonb, status text NOT NULL, attempt integer NOT NULL DEFAULT 1, duration_ms integer, error_code text, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE events (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), session_id uuid NOT NULL REFERENCES sessions(id) ON DELETE CASCADE, interaction_id uuid NOT NULL REFERENCES interactions(id) ON DELETE CASCADE, sequence bigint NOT NULL, type text NOT NULL, channel text NOT NULL, payload jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(session_id, sequence));
CREATE TABLE traces (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), interaction_id uuid NOT NULL REFERENCES interactions(id) ON DELETE CASCADE, parent_id uuid REFERENCES traces(id), span_name text NOT NULL, safe_attributes jsonb NOT NULL DEFAULT '{}', started_at timestamptz NOT NULL, duration_ms integer, model text, prompt_tokens integer, completion_tokens integer, estimated_cost_usd numeric(12,8));
CREATE TABLE citations (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), message_id uuid NOT NULL REFERENCES messages(id) ON DELETE CASCADE, policy_id uuid NOT NULL REFERENCES support_policies(id), chunk_id uuid NOT NULL REFERENCES policy_chunks(id), rank integer NOT NULL, relevance real NOT NULL, excerpt text NOT NULL);
CREATE TABLE eval_cases (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), dataset text NOT NULL, category text NOT NULL, question text NOT NULL, expected_policy_ids jsonb NOT NULL, expected_behavior text NOT NULL, metadata jsonb NOT NULL DEFAULT '{}');
CREATE TABLE eval_runs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), configuration jsonb NOT NULL, status text NOT NULL DEFAULT 'running', created_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz);
CREATE TABLE eval_results (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), run_id uuid NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE, case_id uuid NOT NULL REFERENCES eval_cases(id), output jsonb NOT NULL, metrics jsonb NOT NULL, passed boolean NOT NULL, UNIQUE(run_id, case_id));
"""


def upgrade() -> None:
    for statement in TABLES_SQL.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade() -> None:
    for table in ("eval_results", "eval_runs", "eval_cases", "citations", "traces", "events", "tool_executions", "idempotency_keys", "policy_chunks", "support_policies", "session_facts", "messages", "interactions", "sessions", "customers"):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
