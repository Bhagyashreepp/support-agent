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
    op.execute("""
        CREATE TABLE customers (
          customer_id text PRIMARY KEY, email text UNIQUE NOT NULL, verification_token_hash text NOT NULL,
          tier text NOT NULL, contract_status text NOT NULL, renewal_date date NOT NULL,
          term text NOT NULL, seats integer NOT NULL, cancellation_window_days integer NOT NULL
        );
        CREATE TABLE idempotency_keys (
          key text PRIMARY KEY, action text NOT NULL, result jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE pending_confirmations (
          id uuid PRIMARY KEY, session_id uuid NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
          interaction_id uuid NOT NULL, action text NOT NULL, params jsonb NOT NULL,
          idempotency_key text NOT NULL, status text NOT NULL DEFAULT 'pending', expires_at timestamptz NOT NULL
        );
    """)


def downgrade() -> None:
    op.execute("DROP TABLE pending_confirmations; DROP TABLE idempotency_keys; DROP TABLE customers;")
