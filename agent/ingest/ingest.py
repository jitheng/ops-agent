"""
agent/ingest/ingest.py — Idempotent ingestion pipeline.

Reads policy docs from data/policies/, chunks them via chunker.py,
embeds with OpenAI, and upserts into Neon (documents + chunks tables).
Old chunks are marked superseded on re-ingest rather than deleted.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import date
from pathlib import Path

import yaml
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

from agent.ingest.chunker import chunk_document
from agent.storage.writer import write_log

load_dotenv()

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

_STRATEGIES = Path(__file__).parent / "strategies.yaml"
_POLICIES_DIR = Path(__file__).parent.parent.parent / "data" / "policies"
_METADATA_FILE = _POLICIES_DIR / "metadata.yaml"


def _load_strategies() -> dict:
    with _STRATEGIES.open() as f:
        return yaml.safe_load(f)


def _get_engine():
    url = os.environ["NEON_DATABASE_URL"]
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    elif url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    return create_engine(url)


def _load_metadata() -> list[dict]:
    with _METADATA_FILE.open() as f:
        return yaml.safe_load(f)["documents"]


# ---------------------------------------------------------------------------
# Embedding
# ---------------------------------------------------------------------------

def _embed_texts(texts: list[str], model: str, dimensions: int) -> list[list[float]]:
    from fastembed import TextEmbedding
    embedder = TextEmbedding(model_name=model)
    return [emb.tolist() for emb in embedder.embed(texts)]


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------

def _upsert_document(conn, doc: dict) -> None:
    conn.execute(
        text("""
            INSERT INTO documents (doc_id, title, owner, region, sensitivity, version, effective_date)
            VALUES (:doc_id, :title, :owner, :region, :sensitivity, :version, :effective_date)
            ON CONFLICT (doc_id) DO UPDATE SET
                title = EXCLUDED.title,
                owner = EXCLUDED.owner,
                region = EXCLUDED.region,
                sensitivity = EXCLUDED.sensitivity,
                version = EXCLUDED.version,
                effective_date = EXCLUDED.effective_date,
                ingested_at = NOW()
        """),
        doc,
    )


def _supersede_old_chunks(conn, doc_id: str) -> int:
    result = conn.execute(
        text("""
            UPDATE chunks SET superseded_at = NOW()
            WHERE doc_id = :doc_id AND superseded_at IS NULL
        """),
        {"doc_id": doc_id},
    )
    return result.rowcount


def _insert_chunk(conn, doc_id: str, chunk_id: str, content: str,
                  section_path: str, chunk_index: int, embedding: list[float],
                  token_count: int) -> None:
    conn.execute(
        text("""
            INSERT INTO chunks (chunk_id, doc_id, content, section_path, embedding,
                                token_count, chunk_index)
            VALUES (:chunk_id, :doc_id, :content, :section_path, :embedding,
                    :token_count, :chunk_index)
        """),
        {
            "chunk_id": chunk_id,
            "doc_id": doc_id,
            "content": content,
            "section_path": section_path,
            "embedding": json.dumps(embedding),
            "token_count": token_count,
            "chunk_index": chunk_index,
        },
    )


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def ingest_all() -> None:
    strategies = _load_strategies()
    emb_model: str = strategies["embedding"]["model"]
    emb_dims: int = strategies["embedding"]["dimensions"]

    docs_meta = _load_metadata()
    engine = _get_engine()

    log_records = []

    with engine.begin() as conn:
        for meta in docs_meta:
            doc_id = meta["doc_id"]
            md_path = _POLICIES_DIR / f"{doc_id}.md"
            if not md_path.exists():
                print(f"[WARN] Missing file for {doc_id}, skipping")
                continue

            text_content = md_path.read_text(encoding="utf-8")
            content_hash = hashlib.sha256(text_content.encode()).hexdigest()[:16]

            # Upsert document row
            eff_date = meta.get("effective_date")
            if isinstance(eff_date, str):
                eff_date = date.fromisoformat(eff_date)

            _upsert_document(conn, {
                "doc_id": doc_id,
                "title": meta["title"],
                "owner": meta["owner"],
                "region": meta.get("region", "global"),
                "sensitivity": meta.get("sensitivity", "internal"),
                "version": meta["version"],
                "effective_date": eff_date,
            })

            # Supersede existing chunks
            superseded = _supersede_old_chunks(conn, doc_id)

            # Chunk
            chunks = chunk_document(text_content)
            if not chunks:
                print(f"[WARN] No chunks produced for {doc_id}")
                continue

            # Embed in one batch
            contents = [c.content for c in chunks]
            embeddings = _embed_texts(contents, emb_model, emb_dims)

            # Insert
            for i, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
                chunk_id = f"{doc_id}_{content_hash}_{i}"
                token_count = len(chunk.content) // 4
                _insert_chunk(
                    conn, doc_id, chunk_id, chunk.content,
                    chunk.section_path, chunk.chunk_index,
                    embedding, token_count,
                )

            print(f"[OK] {doc_id}: {superseded} superseded, {len(chunks)} new chunks")
            log_records.append({
                "doc_id": doc_id,
                "version": meta["version"],
                "chunks": len(chunks),
                "superseded": superseded,
                "content_hash": content_hash,
            })

    write_log("ingest.jsonl", {"run": "ingest_all", "docs": log_records})
    print(f"\nIngestion complete. {len(log_records)} documents processed.")


if __name__ == "__main__":
    ingest_all()
