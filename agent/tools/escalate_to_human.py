"""
agent/tools/escalate_to_human.py — Escalation tool bound exclusively to Safety Reviewer.

Creates a TicketStub audit record and logs the escalation event.
"""

from __future__ import annotations

import time
import uuid

from langchain_core.tools import tool

from agent.state import TicketStub
from agent.storage.writer import write_log


@tool
def escalate_to_human(reason: str, trace_id: str = "", user_id_hash: str = "") -> dict:
    """Escalate a query to a human operator when the system cannot safely respond.

    Called by the Safety Reviewer when approved=False and iteration >= 2,
    or when explicit safety threats are detected.

    Args:
        reason: Human-readable description of why escalation is required.
        trace_id: Run trace ID for cross-referencing the audit log.
        user_id_hash: Hashed caller identifier for the ticket record.

    Returns:
        TicketStub dict with ticket_id, reason, created_at, status.
    """
    ticket_id = f"ESC-{uuid.uuid4().hex[:8].upper()}"
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    ticket = TicketStub(
        ticket_id=ticket_id,
        reason=reason,
        created_at=created_at,
        status="open",
    )

    write_log(
        "escalations.jsonl",
        {
            "ticket_id": ticket_id,
            "trace_id": trace_id,
            "user_id_hash": user_id_hash,
            "reason": reason,
            "created_at": created_at,
        },
    )

    return ticket.model_dump()
