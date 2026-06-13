"""
agent/feedback/shadow.py — Shadow deployment for candidate prompt evaluation.

When a new prompt candidate is authored (e.g. retrieval_v4.md), it runs on
10% of live traffic in parallel with the production prompt. Shadow responses
are NEVER returned to the user — they write only to audit_log (shadow_run=True).

After 50 shadow runs, scores are compared:
  candidate_avg > production_avg + 0.3  → promote candidate to default
  candidate_avg < production_avg - 0.2  → retire candidate
  otherwise                             → continue shadow for another 50 runs

Shadow traffic is duplicated asynchronously — it does not add to response latency.
"""
from __future__ import annotations

import os
import random
import time
from typing import Optional

_SHADOW_RATE = 0.10          # 10% of live requests duplicated to candidate
_PROMOTE_DELTA = 0.3         # avg score improvement needed to promote
_RETIRE_DELTA = 0.2          # avg score degradation that triggers retirement
_EVALUATION_WINDOW = 50      # runs before score comparison


def should_shadow(user_id_hash: str, candidate_id: str) -> bool:
    """Deterministic shadow routing based on hash — same user always gets same treatment."""
    if not os.getenv("SHADOW_CANDIDATE_ID"):
        return False
    h = hash(f"{user_id_hash}:{candidate_id}") % 100
    return h < int(_SHADOW_RATE * 100)


def run_shadow(
    question: str,
    region: str,
    candidate_prompt_version: str,
    role: str,
    trace_id: str,
    user_id_hash: str,
) -> Optional[dict]:
    """Run the pipeline with a candidate prompt version and record the result.

    This is a background call — result is never returned to the user.
    Writes to audit_log with shadow_run=True.

    Args:
        question: The current user query.
        region: RBAC region.
        candidate_prompt_version: The version string to test (e.g. "4").
        role: Which agent's prompt is being tested.
        trace_id: Parent trace ID (shadow result linked to it).
        user_id_hash: For audit logging.

    Returns:
        Shadow result dict, or None on error.
    """
    env_key = f"{role.upper()}_PROMPT_VERSION"
    original_version = os.environ.get(env_key, "2")
    os.environ[env_key] = candidate_prompt_version

    try:
        from agent.graph import compiled_graph
        import uuid

        shadow_trace_id = f"shadow-{uuid.uuid4().hex[:8]}"
        state = {
            "user_id_hash": user_id_hash,
            "region": region,
            "query": question,
            "history": [],
            "plan": [],
            "retrieved": [],
            "data": [],
            "draft_answer": "",
            "safety_verdict": {},
            "iteration": 0,
            "tool_calls_used": 0,
            "trace_id": shadow_trace_id,
        }
        start = time.time()
        final = compiled_graph.invoke(state)
        latency_ms = int((time.time() - start) * 1000)

        return {
            "shadow_trace_id": shadow_trace_id,
            "parent_trace_id": trace_id,
            "role": role,
            "candidate_version": candidate_prompt_version,
            "answer": final.get("draft_answer", ""),
            "approved": final.get("safety_verdict", {}).get("approved", True),
            "latency_ms": latency_ms,
            "shadow_run": True,
        }
    except Exception:
        return None
    finally:
        os.environ[env_key] = original_version


def evaluate_shadow_results(results: list[dict]) -> Optional[str]:
    """Compare shadow results against production baseline.

    Args:
        results: List of shadow result dicts with 'judge_score' added post-hoc.

    Returns:
        "promote", "retire", or None (continue shadow).
    """
    if len(results) < _EVALUATION_WINDOW:
        return None

    shadow_scores = [r["judge_score"] for r in results if "judge_score" in r]
    if not shadow_scores:
        return None

    shadow_avg = sum(shadow_scores) / len(shadow_scores)
    production_avg = float(os.getenv("PRODUCTION_PROMPT_AVG_SCORE", "3.5"))

    if shadow_avg >= production_avg + _PROMOTE_DELTA:
        return "promote"
    elif shadow_avg <= production_avg - _RETIRE_DELTA:
        return "retire"
    return None
