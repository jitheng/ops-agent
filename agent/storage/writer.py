"""
agent/storage/writer.py — Centralised write gateway with PII scrubbing.

ALL writes to Neon and log files must go through this module.
Never write raw user text, emails, phone numbers, or card numbers directly
to any storage layer.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# PII scrubbing patterns
# ---------------------------------------------------------------------------

_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
_PHONE_RE = re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b")
_CARD_RE = re.compile(r"\b(?:\d[ \-]?){13,19}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_NAME_RE = re.compile(r"\b([A-Z][a-z]+ [A-Z][a-z]+)\b")  # rough first-last heuristic

_REDACTED = "[REDACTED]"


def scrub_pii(text: str) -> str:
    """Replace known PII patterns with [REDACTED].

    Applied to all text before storage. Order matters: card numbers first
    (they overlap with phone heuristics on some edge cases).
    """
    text = _CARD_RE.sub(_REDACTED, text)
    text = _SSN_RE.sub(_REDACTED, text)
    text = _EMAIL_RE.sub(_REDACTED, text)
    text = _PHONE_RE.sub(_REDACTED, text)
    return text


def scrub_dict(obj: Any) -> Any:
    """Recursively scrub PII from a dict/list/str structure."""
    if isinstance(obj, str):
        return scrub_pii(obj)
    if isinstance(obj, dict):
        return {k: scrub_dict(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub_dict(item) for item in obj]
    return obj


# ---------------------------------------------------------------------------
# JSONL log writer
# ---------------------------------------------------------------------------

_LOG_DIR = Path(__file__).parent.parent.parent / "logs"


def write_log(filename: str, record: dict) -> None:
    """Append a scrubbed record to a JSONL log file under logs/.

    Args:
        filename: Basename of the log file, e.g. ``"phase2_baseline_runs.jsonl"``.
        record: Dict to serialise. PII is scrubbed before write.
    """
    _LOG_DIR.mkdir(exist_ok=True)
    path = _LOG_DIR / filename
    clean = scrub_dict(record)
    clean.setdefault("ts", time.time())
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(clean, default=str) + "\n")


# ---------------------------------------------------------------------------
# Neon / SQLAlchemy write helpers
# ---------------------------------------------------------------------------

def write_message(conn, user_id_hash: str, trace_id: str, role: str, content: str) -> None:
    """Insert a PII-scrubbed message into the messages table.

    Args:
        conn: SQLAlchemy connection or session.
        user_id_hash: Hashed user identifier.
        trace_id: LangGraph run trace ID.
        role: One of ``"user"`` or ``"assistant"``.
        content: Raw message text — will be scrubbed before insertion.
    """
    from sqlalchemy import text as sa_text

    clean_content = scrub_pii(content)
    conn.execute(
        sa_text(
            "INSERT INTO messages (user_id_hash, trace_id, role, content, ts) "
            "VALUES (:user_id_hash, :trace_id, :role, :content, NOW())"
        ),
        {
            "user_id_hash": user_id_hash,
            "trace_id": trace_id,
            "role": role,
            "content": clean_content,
        },
    )


def write_audit(
    conn,
    user_id_hash: str,
    trace_id: str,
    action: str,
    resource: str,
    details: dict | None = None,
) -> None:
    """Append an immutable audit record to the audit_log table.

    Args:
        conn: SQLAlchemy connection or session.
        user_id_hash: Actor who triggered the action.
        trace_id: Run trace ID for cross-reference.
        action: Short action label, e.g. ``"tool_call"``, ``"rbac_check"``.
        resource: Resource identifier, e.g. ``"get_policy"``, ``"query_orders"``.
        details: Optional dict of extra metadata — scrubbed before insert.
    """
    from sqlalchemy import text as sa_text

    clean_details = scrub_dict(details or {})
    conn.execute(
        sa_text(
            "INSERT INTO audit_log (user_id_hash, trace_id, action, resource, details, ts) "
            "VALUES (:user_id_hash, :trace_id, :action, :resource, CAST(:details AS jsonb), NOW())"
        ),
        {
            "user_id_hash": user_id_hash,
            "trace_id": trace_id,
            "action": action,
            "resource": resource,
            "details": json.dumps(clean_details),
        },
    )


def write_feedback(
    conn,
    user_id_hash: str,
    trace_id: str,
    signal: str,
    value: int,
    reason: str = "",
) -> None:
    """Record explicit feedback (thumbs up/down) in the feedback table.

    Args:
        conn: SQLAlchemy connection or session.
        user_id_hash: Hashed user identifier.
        trace_id: The trace/run this feedback refers to.
        signal: One of ``"explicit_thumbs_up"`` or ``"explicit_thumbs_down"``.
        value: ``1`` for positive, ``-1`` for negative.
        reason: Optional free-text reason — scrubbed.
    """
    from sqlalchemy import text as sa_text

    conn.execute(
        sa_text(
            "INSERT INTO feedback (user_id_hash, trace_id, signal, value, reason, ts) "
            "VALUES (:user_id_hash, :trace_id, :signal, :value, :reason, NOW())"
        ),
        {
            "user_id_hash": user_id_hash,
            "trace_id": trace_id,
            "signal": signal,
            "value": value,
            "reason": scrub_pii(reason),
        },
    )
