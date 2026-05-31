"""
api/main.py — FastAPI entry point for the Ops Copilot.

Endpoints:
  POST /ask          — submit a query to the LangGraph pipeline
  GET  /health       — liveness probe
  GET  /me/adaptations   — list user-specific adaptations (stub)
  DELETE /me/adaptations — clear user adaptations (stub)
"""

from __future__ import annotations

import hashlib
import os
import time
import uuid
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

load_dotenv()

app = FastAPI(
    title="Ops Copilot",
    description="Enterprise Multi-Agent AI Operations Copilot",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class AskRequest(BaseModel):
    query: str
    region: str = "EU-West"
    history: list = []


class AskResponse(BaseModel):
    answer: str
    trace_id: str
    approved: bool
    citations: list = []
    latency_ms: int


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_user_id_hash(authorization: str) -> str:
    """Derive a stable hash from the bearer token — never store the raw token."""
    token = authorization.replace("Bearer ", "").strip()
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def _check_kill_switch() -> None:
    if os.getenv("OPS_COPILOT_ENABLED", "true").lower() == "false":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service temporarily disabled.",
        )


def _check_rate_limit(user_id_hash: str) -> None:
    # Stub — full implementation in Phase 8.5
    pass


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/health")
def health() -> dict:
    return {"status": "ok", "ts": time.time()}


@app.post("/ask", response_model=AskResponse)
async def ask(
    request: AskRequest,
    authorization: str = Header(default="Bearer anonymous"),
) -> AskResponse:
    """Submit a query to the Ops Copilot LangGraph pipeline."""
    _check_kill_switch()

    user_id_hash = _get_user_id_hash(authorization)
    trace_id = f"run-{uuid.uuid4().hex[:12]}"

    _check_rate_limit(user_id_hash)

    start = time.time()

    # Build initial GraphState
    initial_state = {
        "user_id_hash": user_id_hash,
        "region": request.region,
        "query": request.query,
        "history": request.history,
        "plan": [],
        "retrieved": [],
        "data": [],
        "draft_answer": "",
        "safety_verdict": {},
        "iteration": 0,
        "tool_calls_used": 0,
        "trace_id": trace_id,
    }

    try:
        from agent.graph import compiled_graph
        final_state = compiled_graph.invoke(initial_state)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Pipeline error: {exc}",
        )

    latency_ms = int((time.time() - start) * 1000)

    verdict = final_state.get("safety_verdict", {})
    approved = verdict.get("approved", True)

    if approved:
        answer = final_state.get("draft_answer", "")
    else:
        answer = verdict.get("redacted_answer", "I'm unable to answer that request safely.")

    # Extract citations from retrieved chunks
    citations = [
        {
            "doc_id": c.get("doc_id", ""),
            "section_path": c.get("section_path", ""),
            "version": c.get("version", ""),
        }
        for c in final_state.get("retrieved", [])
        if c.get("doc_id") and not c.get("no_coverage")
    ]

    return AskResponse(
        answer=answer,
        trace_id=trace_id,
        approved=approved,
        citations=citations,
        latency_ms=latency_ms,
    )


@app.get("/me/adaptations")
def get_adaptations(
    authorization: str = Header(default="Bearer anonymous"),
) -> dict:
    """Return user-specific adaptation settings (stub for Phase 7)."""
    user_id_hash = _get_user_id_hash(authorization)
    return {"user_id_hash": user_id_hash, "adaptations": []}


@app.delete("/me/adaptations")
def delete_adaptations(
    authorization: str = Header(default="Bearer anonymous"),
) -> dict:
    """Clear user adaptations (stub for Phase 7)."""
    user_id_hash = _get_user_id_hash(authorization)
    return {"user_id_hash": user_id_hash, "cleared": True}
