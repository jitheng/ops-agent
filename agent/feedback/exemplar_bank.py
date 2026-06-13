"""
agent/feedback/exemplar_bank.py — Approved Q&A exemplar retrieval and storage.

Approved exemplars are stored in the Neon approved_exemplars table:
  query_embedding  vector(384)   — fastembed BAAI/bge-small-en-v1.5
  question         TEXT          — PII-scrubbed question text
  answer           TEXT          — approved response
  doc_ids          JSONB         — which policy documents were cited
  promoted_at      TIMESTAMPTZ
  promoted_by      TEXT          — user_id_hash of approver

During Coordinator synthesis: top-1 exemplar within cosine distance 0.15
is injected into the synthesis prompt as a few-shot example.

Requires: NEON_DATABASE_URL in environment, Neon schema migration 001 applied.
"""
from __future__ import annotations

import os
from typing import Optional

_EXEMPLAR_DISTANCE_THRESHOLD = 0.15  # cosine distance (lower = more similar)
_EXEMPLAR_INJECT_TEMPLATE = (
    "[EXEMPLAR — approved answer for similar query]\n"
    "Q: {question}\n"
    "A: {answer}\n"
    "[/EXEMPLAR]\n\n"
)


def _embed_query(text: str) -> list[float]:
    """Embed a query using the same model as the ingest pipeline."""
    import yaml
    from pathlib import Path
    from fastembed import TextEmbedding

    root = Path(__file__).parent.parent.parent
    cfg = yaml.safe_load((root / "agent/ingest/strategies.yaml").read_text())
    model_name: str = cfg["embedding"]["model"]
    embedder = TextEmbedding(model_name=model_name)
    return next(embedder.embed([text])).tolist()


def find_exemplar(question: str, region: str) -> Optional[dict]:
    """Return the closest approved exemplar for this question and region.

    Returns None if no exemplar is within the distance threshold or if the
    exemplar bank is empty (expected during cold-start before live traffic).

    Args:
        question: The current user query (PII-scrubbed).
        region: RBAC region — exemplars are region-partitioned.

    Returns:
        Dict with 'question' and 'answer' keys, or None.
    """
    try:
        from sqlalchemy import create_engine, text

        url = os.getenv("NEON_DATABASE_URL", "")
        if not url:
            return None
        if url.startswith("postgresql://") and not url.startswith("postgresql+psycopg"):
            url = url.replace("postgresql://", "postgresql+psycopg://", 1)

        embedding = _embed_query(question)
        engine = create_engine(url)
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT question, answer, "
                    "1 - (query_embedding <=> CAST(:emb AS vector)) AS similarity "
                    "FROM approved_exemplars "
                    "WHERE (region = :region OR region = 'global') "
                    "  AND superseded_at IS NULL "
                    "ORDER BY query_embedding <=> CAST(:emb AS vector) "
                    "LIMIT 1"
                ),
                {"emb": str(embedding), "region": region},
            ).fetchone()

        if row is None:
            return None
        similarity = float(row[2])
        distance = 1.0 - similarity
        if distance > _EXEMPLAR_DISTANCE_THRESHOLD:
            return None
        return {"question": row[0], "answer": row[1], "distance": distance}

    except Exception:
        return None


def build_exemplar_prompt(exemplar: dict) -> str:
    """Format an exemplar for injection into the Coordinator synthesis prompt."""
    return _EXEMPLAR_INJECT_TEMPLATE.format(
        question=exemplar["question"],
        answer=exemplar["answer"],
    )


def store_exemplar(
    question: str,
    answer: str,
    region: str,
    doc_ids: list[str],
    query_embedding: list[float],
    promoted_by: str,
) -> bool:
    """Write an approved exemplar to the Neon approved_exemplars table.

    All string fields are PII-scrubbed by the caller before passing here.

    Returns True on success, False on any DB error.
    """
    try:
        from sqlalchemy import create_engine, text
        import json

        url = os.getenv("NEON_DATABASE_URL", "")
        if not url:
            return False
        if url.startswith("postgresql://") and not url.startswith("postgresql+psycopg"):
            url = url.replace("postgresql://", "postgresql+psycopg://", 1)

        engine = create_engine(url)
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO approved_exemplars "
                    "(question, answer, region, doc_ids, query_embedding, promoted_by) "
                    "VALUES (:q, :a, :r, CAST(:doc_ids AS jsonb), "
                    "CAST(:emb AS vector), :promoted_by)"
                ),
                {
                    "q": question,
                    "a": answer,
                    "r": region,
                    "doc_ids": json.dumps(doc_ids),
                    "emb": str(query_embedding),
                    "promoted_by": promoted_by,
                },
            )
        return True
    except Exception:
        return False
