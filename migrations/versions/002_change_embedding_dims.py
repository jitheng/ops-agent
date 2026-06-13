"""002_change_embedding_dims

Switch embedding dimensions from 1536 (OpenAI) to 384 (fastembed bge-small-en-v1.5).
Tables are empty at this point so DROP/ADD is safe.

Revision ID: 002
Revises: 001
Create Date: 2025-01-01 00:00:01.000000
"""

from alembic import op

revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None

_TABLES = [
    ("chunks", "embedding"),
    ("approved_exemplars", "query_embedding"),
    ("response_cache", "query_embedding"),
]


def upgrade() -> None:
    for table, col in _TABLES:
        op.execute(f"DROP INDEX IF EXISTS {table.rstrip('s')}s_embedding_idx")
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {col}")
        op.execute(f"ALTER TABLE {table} ADD COLUMN {col} vector(384)")

    op.execute("""
        CREATE INDEX IF NOT EXISTS chunks_embedding_idx
        ON chunks USING ivfflat (embedding vector_cosine_ops)
        WITH (lists = 100)
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS exemplars_embedding_idx
        ON approved_exemplars USING ivfflat (query_embedding vector_cosine_ops)
        WITH (lists = 10)
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS response_cache_embedding_idx
        ON response_cache USING ivfflat (query_embedding vector_cosine_ops)
        WITH (lists = 10)
    """)


def downgrade() -> None:
    for table, col in _TABLES:
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {col}")
        op.execute(f"ALTER TABLE {table} ADD COLUMN {col} vector(1536)")
