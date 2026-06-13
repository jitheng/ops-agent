"""
agent/tools/get_policy.py — Retrieval tool bound to the Retrieval Specialist.

Performs semantic search over the chunks table using pgvector cosine similarity.
RBAC filter is applied server-side in SQL WHERE — never post-filtered in Python.
"""

from __future__ import annotations

import os
from typing import Any

from langchain_core.tools import tool

from agent.state import RetrievedChunk
from agent.storage.writer import write_audit


@tool
def get_policy(topic: str, region: str, user_id_hash: str = "", trace_id: str = "") -> list[dict]:
    """Search the policy corpus for chunks relevant to a topic.

    RBAC filter is applied as a SQL WHERE clause — only chunks whose document
    region matches the caller's region (or 'global') are returned.

    Args:
        topic: The policy topic or question to search for.
        region: The caller's RBAC region (e.g. "EU-West", "APAC", "Americas").
        user_id_hash: Caller identifier for audit logging.
        trace_id: Run trace ID for audit logging.

    Returns:
        List of RetrievedChunk dicts above the cosine similarity threshold.
        Returns [{"no_coverage": True, "topic": topic}] if no chunks qualify.
    """
    try:
        return _search_pgvector(topic, region, user_id_hash, trace_id)
    except Exception as exc:
        # Return structured error so Coordinator can handle gracefully
        return [{"error": str(exc), "topic": topic, "no_coverage": True}]


def _search_pgvector(
    topic: str,
    region: str,
    user_id_hash: str,
    trace_id: str,
) -> list[dict]:
    """Execute pgvector similarity search with RBAC filter."""
    import yaml
    from pathlib import Path
    from sqlalchemy import create_engine, text

    root = Path(__file__).parent.parent.parent
    strategy_cfg = yaml.safe_load((root / "agent/ingest/strategies.yaml").read_text())
    threshold: float = strategy_cfg["retrieval"]["cosine_threshold"]
    k: int = strategy_cfg["retrieval"]["k"]

    db_url = os.environ["NEON_DATABASE_URL"]
    if db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+psycopg://", 1)
    elif db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql+psycopg://", 1)
    engine = create_engine(db_url)

    # Generate query embedding
    embedding = _embed(topic)
    embedding_str = "[" + ",".join(str(x) for x in embedding) + "]"

    sql = text("""
        SELECT
            c.chunk_id,
            c.content,
            c.section_path,
            c.doc_id,
            d.version,
            1 - (c.embedding <=> CAST(:embedding AS vector)) AS score
        FROM chunks c
        JOIN documents d ON d.doc_id = c.doc_id
        WHERE c.superseded_at IS NULL
          AND (d.region = :region OR d.region = 'global')
          AND 1 - (c.embedding <=> CAST(:embedding AS vector)) >= :threshold
        ORDER BY c.embedding <=> CAST(:embedding AS vector)
        LIMIT :k
    """)

    with engine.connect() as conn:
        rows = conn.execute(
            sql,
            {
                "embedding": embedding_str,
                "region": region,
                "threshold": threshold,
                "k": k,
            },
        ).fetchall()

        if trace_id:
            write_audit(
                conn,
                user_id_hash=user_id_hash,
                trace_id=trace_id,
                action="tool_call",
                resource="get_policy",
                details={"topic": topic, "region": region, "hits": len(rows)},
            )
            conn.commit()

    if not rows:
        return [{"no_coverage": True, "topic": topic, "content": "", "doc_id": "", "section_path": "", "version": "", "score": 0.0}]

    return [
        RetrievedChunk(
            content=row.content,
            doc_id=row.doc_id,
            section_path=row.section_path,
            version=row.version,
            score=float(row.score),
        ).model_dump()
        for row in rows
    ]


def _embed(text_input: str) -> list[float]:
    """Generate a query embedding using fastembed (matches ingest embeddings)."""
    import yaml
    from pathlib import Path
    from fastembed import TextEmbedding

    root = Path(__file__).parent.parent.parent
    strategy_cfg = yaml.safe_load((root / "agent/ingest/strategies.yaml").read_text())
    model_name: str = strategy_cfg["embedding"]["model"]

    embedder = TextEmbedding(model_name=model_name)
    return next(embedder.embed([text_input])).tolist()
