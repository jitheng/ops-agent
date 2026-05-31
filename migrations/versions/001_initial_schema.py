"""001_initial_schema

Creates the full Neon PostgreSQL schema for the Ops Copilot:
vector layer (pgvector), relational layer, and RBAC/audit tables.

Revision ID: 001
Revises:
Create Date: 2025-01-01 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Enable extensions
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    # -----------------------------------------------------------------------
    # Vector layer
    # -----------------------------------------------------------------------

    op.execute("""
        CREATE TABLE IF NOT EXISTS documents (
            doc_id          TEXT PRIMARY KEY,
            title           TEXT NOT NULL,
            owner           TEXT NOT NULL,
            region          TEXT NOT NULL DEFAULT 'global',
            sensitivity     TEXT NOT NULL DEFAULT 'internal',
            version         TEXT NOT NULL,
            effective_date  DATE,
            ingested_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS chunks (
            chunk_id        TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
            doc_id          TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
            content         TEXT NOT NULL,
            section_path    TEXT NOT NULL DEFAULT '',
            embedding       vector(1536),
            token_count     INT,
            chunk_index     INT NOT NULL DEFAULT 0,
            superseded_at   TIMESTAMPTZ,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)

    # ivfflat index for approximate nearest-neighbour search
    op.execute("""
        CREATE INDEX IF NOT EXISTS chunks_embedding_idx
        ON chunks USING ivfflat (embedding vector_cosine_ops)
        WITH (lists = 100)
    """)
    op.execute("CREATE INDEX IF NOT EXISTS chunks_doc_id_idx ON chunks(doc_id)")
    op.execute("CREATE INDEX IF NOT EXISTS chunks_superseded_idx ON chunks(superseded_at) WHERE superseded_at IS NULL")

    op.execute("""
        CREATE TABLE IF NOT EXISTS approved_exemplars (
            exemplar_id     TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
            query           TEXT NOT NULL,
            answer          TEXT NOT NULL,
            query_embedding vector(1536),
            promoted_by     TEXT,
            promoted_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)

    op.execute("""
        CREATE INDEX IF NOT EXISTS exemplars_embedding_idx
        ON approved_exemplars USING ivfflat (query_embedding vector_cosine_ops)
        WITH (lists = 10)
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS response_cache (
            cache_key       TEXT PRIMARY KEY,
            query_embedding vector(1536),
            query_text      TEXT NOT NULL,
            answer          TEXT NOT NULL,
            user_id_hash    TEXT NOT NULL,
            region          TEXT NOT NULL,
            role            TEXT NOT NULL DEFAULT 'operator',
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            expires_at      TIMESTAMPTZ NOT NULL
        )
    """)

    op.execute("""
        CREATE INDEX IF NOT EXISTS response_cache_embedding_idx
        ON response_cache USING ivfflat (query_embedding vector_cosine_ops)
        WITH (lists = 10)
    """)
    op.execute("CREATE INDEX IF NOT EXISTS response_cache_expires_idx ON response_cache(expires_at)")

    # -----------------------------------------------------------------------
    # Relational layer
    # -----------------------------------------------------------------------

    op.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            conversation_id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
            user_id_hash    TEXT NOT NULL,
            region          TEXT NOT NULL,
            started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            summary         TEXT,
            summary_updated_at TIMESTAMPTZ
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS conversations_user_idx ON conversations(user_id_hash)")

    op.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            message_id      TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
            conversation_id TEXT REFERENCES conversations(conversation_id) ON DELETE CASCADE,
            user_id_hash    TEXT NOT NULL,
            trace_id        TEXT NOT NULL,
            role            TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
            content         TEXT NOT NULL,
            ts              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS messages_trace_idx ON messages(trace_id)")
    op.execute("CREATE INDEX IF NOT EXISTS messages_user_idx ON messages(user_id_hash)")

    op.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            feedback_id     TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
            user_id_hash    TEXT NOT NULL,
            trace_id        TEXT NOT NULL,
            signal          TEXT NOT NULL,
            value           INT NOT NULL,
            reason          TEXT NOT NULL DEFAULT '',
            ts              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS feedback_user_idx ON feedback(user_id_hash)")
    op.execute("CREATE INDEX IF NOT EXISTS feedback_trace_idx ON feedback(trace_id)")

    op.execute("""
        CREATE TABLE IF NOT EXISTS interaction_signals (
            signal_id       TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
            user_id_hash    TEXT NOT NULL,
            trace_id        TEXT NOT NULL,
            signal_type     TEXT NOT NULL,
            metadata        JSONB NOT NULL DEFAULT '{}',
            ts              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS resolution_status (
            resolution_id   TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
            user_id_hash    TEXT NOT NULL,
            trace_id        TEXT NOT NULL,
            topic           TEXT NOT NULL,
            status          TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved', 'escalated')),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS acl (
            acl_id          TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
            user_id_hash    TEXT NOT NULL,
            role            TEXT NOT NULL DEFAULT 'operator',
            region          TEXT NOT NULL,
            granted_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (user_id_hash, region)
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS acl_user_idx ON acl(user_id_hash)")

    # Immutable audit log — no UPDATE or DELETE permitted by convention
    op.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            log_id          TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
            user_id_hash    TEXT NOT NULL,
            trace_id        TEXT NOT NULL,
            action          TEXT NOT NULL,
            resource        TEXT NOT NULL,
            details         JSONB NOT NULL DEFAULT '{}',
            ts              TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS audit_log_trace_idx ON audit_log(trace_id)")
    op.execute("CREATE INDEX IF NOT EXISTS audit_log_user_idx ON audit_log(user_id_hash)")
    op.execute("CREATE INDEX IF NOT EXISTS audit_log_ts_idx ON audit_log(ts)")

    op.execute("""
        CREATE TABLE IF NOT EXISTS metrics (
            bucket_start    TIMESTAMPTZ NOT NULL,
            region          TEXT NOT NULL,
            total_requests  INT NOT NULL DEFAULT 0,
            total_tokens    BIGINT NOT NULL DEFAULT 0,
            total_cost_usd  NUMERIC(10,4) NOT NULL DEFAULT 0,
            refusal_count   INT NOT NULL DEFAULT 0,
            citation_count  INT NOT NULL DEFAULT 0,
            p50_latency_ms  INT,
            p95_latency_ms  INT,
            p99_latency_ms  INT,
            PRIMARY KEY (bucket_start, region)
        )
    """)

    op.execute("""
        CREATE TABLE IF NOT EXISTS user_prefs (
            user_id_hash    TEXT PRIMARY KEY,
            timezone        TEXT NOT NULL DEFAULT 'UTC',
            default_region  TEXT NOT NULL DEFAULT 'global',
            comm_style      TEXT NOT NULL DEFAULT 'concise',
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)

    # Orders table for the query_orders tool
    op.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            order_id        TEXT PRIMARY KEY,
            region          TEXT NOT NULL,
            status          TEXT NOT NULL,
            created_at      TIMESTAMPTZ NOT NULL,
            fulfilment_at   TIMESTAMPTZ,
            amount          NUMERIC(12,2) NOT NULL,
            currency        TEXT NOT NULL DEFAULT 'USD'
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS orders_region_idx ON orders(region)")
    op.execute("CREATE INDEX IF NOT EXISTS orders_created_idx ON orders(created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS orders_status_idx ON orders(status)")

    # Incidents table
    op.execute("""
        CREATE TABLE IF NOT EXISTS incidents (
            incident_id     TEXT PRIMARY KEY,
            region          TEXT NOT NULL,
            severity        TEXT NOT NULL CHECK (severity IN ('P0','P1','P2','P3')),
            type            TEXT NOT NULL,
            started_at      TIMESTAMPTZ NOT NULL,
            resolved_at     TIMESTAMPTZ,
            description     TEXT NOT NULL DEFAULT ''
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS incidents_region_idx ON incidents(region)")
    op.execute("CREATE INDEX IF NOT EXISTS incidents_started_idx ON incidents(started_at)")


def downgrade() -> None:
    tables = [
        "incidents", "orders", "user_prefs", "metrics", "audit_log",
        "acl", "resolution_status", "interaction_signals", "feedback",
        "messages", "conversations", "response_cache", "approved_exemplars",
        "chunks", "documents",
    ]
    for table in tables:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.execute("DROP EXTENSION IF EXISTS vector")
