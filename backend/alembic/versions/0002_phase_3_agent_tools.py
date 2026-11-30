"""Phase 3 customers, idempotency, and pending confirmations.

Revision ID: 0002_phase_3
Revises: 0001_phase_1
"""

from alembic import op

revision = "0002_phase_3"
down_revision = "0001_phase_1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Execute one statement at a time: asyncpg rejects multi-command prepared
    # statements. The first migration in newer fresh installs already owns the
    # customers and idempotency tables, while this revision must remain usable
    # for databases created from the older Phase 1 schema.
    op.execute("""
        CREATE TABLE IF NOT EXISTS customers (
          customer_id text PRIMARY KEY, email text UNIQUE NOT NULL, verification_token_hash text NOT NULL,
          tier text NOT NULL, contract_status text NOT NULL, renewal_date date NOT NULL,
          term text NOT NULL, seats integer NOT NULL, cancellation_window_days integer NOT NULL
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS idempotency_keys (
          key text PRIMARY KEY, action text NOT NULL, result jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS pending_confirmations (
          id uuid PRIMARY KEY, session_id uuid NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
          interaction_id uuid NOT NULL, action text NOT NULL, params jsonb NOT NULL,
          idempotency_key text NOT NULL, status text NOT NULL DEFAULT 'pending', expires_at timestamptz NOT NULL
        )
    """)


def downgrade() -> None:
    # customers and idempotency_keys are owned by the preceding revision on
    # current installations and must survive a downgrade to it.
    op.execute("DROP TABLE IF EXISTS pending_confirmations")
