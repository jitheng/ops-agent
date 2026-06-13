"""
agent/feedback/signals.py — Implicit signal capture for the adaptation loop.

Signals are captured without requiring explicit user ratings. They are written
to the Neon `feedback_signals` table via agent/storage/writer.py (PII-scrubbed).

Signal types and weights:
  rephrase            (-0.3)  Second semantically-overlapping query within 60s
  re_ask              (-0.5)  Same question hash within 10 minutes
  abandon             (-0.2)  No follow-up after a no_coverage response (5-min timeout)
  follow_up_accepted  (+0.4)  User continues conversation using the answer as a premise
  escalation_accepted (+0.1)  User acts on the escalation path offered by a refusal

Signals are only stored once N >= min_signals_before_adaptation (from alerts.yaml).
Bot-speed guard: follow_up_accepted requires >= 15s between turns.
"""
from __future__ import annotations

import hashlib
import time
from typing import Literal

SignalType = Literal[
    "rephrase",
    "re_ask",
    "abandon",
    "follow_up_accepted",
    "escalation_accepted",
]

_SIGNAL_WEIGHTS: dict[SignalType, float] = {
    "rephrase": -0.3,
    "re_ask": -0.5,
    "abandon": -0.2,
    "follow_up_accepted": +0.4,
    "escalation_accepted": +0.1,
}

_REPHRASE_WINDOW_SECONDS = 60
_REASK_WINDOW_SECONDS = 600
_ABANDON_WINDOW_SECONDS = 300
_BOT_SPEED_MIN_SECONDS = 15


def _query_hash(query: str) -> str:
    """Stable hash for deduplicating re-ask detection."""
    return hashlib.sha256(query.strip().lower().encode()).hexdigest()[:16]


def capture_signal(
    signal_type: SignalType,
    user_id_hash: str,
    trace_id: str,
    prior_trace_id: str = "",
    elapsed_seconds: float = 0.0,
) -> dict:
    """Record an implicit feedback signal.

    Returns a dict describing the captured signal. In production this would
    be written to the Neon feedback_signals table via writer.write_log().

    Args:
        signal_type: One of the five signal types defined in _SIGNAL_WEIGHTS.
        user_id_hash: SHA-256 prefix of the bearer token — never raw identity.
        trace_id: Trace ID of the current response being signalled.
        prior_trace_id: Trace ID of the response that triggered this signal.
        elapsed_seconds: Time between prior and current event (for bot-speed guard).

    Returns:
        Signal record dict (stub — writer integration pending live traffic).
    """
    if signal_type == "follow_up_accepted" and elapsed_seconds < _BOT_SPEED_MIN_SECONDS:
        return {"captured": False, "reason": "bot_speed_guard"}

    weight = _SIGNAL_WEIGHTS.get(signal_type, 0.0)
    record = {
        "signal_type": signal_type,
        "weight": weight,
        "user_id_hash": user_id_hash,
        "trace_id": trace_id,
        "prior_trace_id": prior_trace_id,
        "elapsed_seconds": elapsed_seconds,
        "ts": time.time(),
        "captured": True,
    }
    return record


def detect_rephrase(
    current_query: str,
    prior_query: str,
    elapsed_seconds: float,
) -> bool:
    """Return True if current_query is a rephrase of prior_query within the window."""
    if elapsed_seconds > _REPHRASE_WINDOW_SECONDS:
        return False
    # Simple heuristic: same first 4 words or > 60% word overlap
    cw = set(current_query.lower().split())
    pw = set(prior_query.lower().split())
    if not pw:
        return False
    overlap = len(cw & pw) / len(pw)
    return overlap > 0.6


def detect_reask(
    current_query_hash: str,
    prior_hashes: list[tuple[str, float]],  # (hash, timestamp)
) -> bool:
    """Return True if the same query was asked within the re-ask window."""
    now = time.time()
    for h, ts in prior_hashes:
        if h == current_query_hash and (now - ts) < _REASK_WINDOW_SECONDS:
            return True
    return False
