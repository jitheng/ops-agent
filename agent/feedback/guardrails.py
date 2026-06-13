"""
agent/feedback/guardrails.py — Bias and abuse prevention for the feedback loop.

Guards applied before any signal or exemplar is written to the database:

1. Injection via feedback    — exemplar text truncated + PII-scrubbed before storage
2. Bias amplification        — diversity alert if >30% of exemplars cite the same doc_id
3. Abuse via signal spoofing — follow_up_accepted requires >=15s between turns
4. Exemplar poisoning        — human review required; no automated promotion path
5. Scope creep               — exemplar bank is query-only; cannot modify MUTATION_VERBS,
                               safety rubric, or RBAC rules

All guards run synchronously before writer.write_log() is called.
"""
from __future__ import annotations

import re

_MAX_EXEMPLAR_CHARS = 600
_BIAS_DOC_THRESHOLD = 0.30      # >30% same doc_id in rolling window → alert
_BIAS_ROLLING_WINDOW = 100       # window size for doc_id diversity check
_BOT_SPEED_MIN_SECONDS = 15.0

# PII patterns (same as agent/storage/writer.py — duplicated here for self-containment)
_PII_PATTERNS = [
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b"),  # email
    re.compile(r"\b(?:\+44|0)\d{10}\b"),                                   # UK phone
    re.compile(r"\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b"),               # card number
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),                                   # SSN
]


def scrub_exemplar_text(text: str) -> str:
    """Truncate to max length and remove PII patterns from exemplar content."""
    for pattern in _PII_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text[:_MAX_EXEMPLAR_CHARS].strip()


def check_diversity(
    doc_ids: list[str],
    recent_exemplar_doc_ids: list[str],
) -> dict:
    """Check if promoting this exemplar would exceed the doc_id concentration threshold.

    Args:
        doc_ids: Doc IDs cited in the candidate exemplar.
        recent_exemplar_doc_ids: Doc IDs from the last _BIAS_ROLLING_WINDOW exemplars.

    Returns:
        Dict with 'allow' (bool) and 'dominant_doc' (str or None).
    """
    window = recent_exemplar_doc_ids[-_BIAS_ROLLING_WINDOW:]
    if not window:
        return {"allow": True, "dominant_doc": None}

    for doc_id in doc_ids:
        count = window.count(doc_id) + 1  # +1 for the candidate
        concentration = count / len(window)
        if concentration > _BIAS_DOC_THRESHOLD:
            return {"allow": False, "dominant_doc": doc_id, "concentration": concentration}

    return {"allow": True, "dominant_doc": None}


def validate_signal(signal: dict) -> dict:
    """Apply all signal-level guards before recording.

    Args:
        signal: Signal dict from signals.capture_signal().

    Returns:
        Validated signal dict with 'valid' key added.
    """
    if not signal.get("captured"):
        return {**signal, "valid": False, "rejection_reason": "not_captured"}

    # Bot-speed guard for follow_up_accepted
    if signal.get("signal_type") == "follow_up_accepted":
        elapsed = signal.get("elapsed_seconds", 0.0)
        if elapsed < _BOT_SPEED_MIN_SECONDS:
            return {**signal, "valid": False, "rejection_reason": "bot_speed"}

    # Adversarial correlation check: signals from users with high refusal rates
    # are down-weighted (full implementation requires rolling refusal rate per user)
    # Threshold from alerts.yaml: adversarial_correlation_threshold: 0.7
    # Stub: always valid (correlation check requires live traffic history)

    return {**signal, "valid": True}


def validate_exemplar_for_promotion(
    question: str,
    answer: str,
    doc_ids: list[str],
    recent_exemplar_doc_ids: list[str],
    approved_by_human: bool,
) -> dict:
    """Run all exemplar-level guards before promotion.

    Args:
        question: Candidate question text (will be scrubbed).
        answer: Candidate answer text (will be scrubbed).
        doc_ids: Policy documents cited in the answer.
        recent_exemplar_doc_ids: Existing exemplar doc IDs for diversity check.
        approved_by_human: Must be True — no automated promotion.

    Returns:
        Dict with 'allow' (bool) and 'reason' (str).
    """
    if not approved_by_human:
        return {"allow": False, "reason": "human_review_required"}

    diversity = check_diversity(doc_ids, recent_exemplar_doc_ids)
    if not diversity["allow"]:
        return {
            "allow": False,
            "reason": f"diversity_threshold_exceeded:{diversity['dominant_doc']}",
        }

    # Scope guard: exemplar content must not reference internal implementation
    _FORBIDDEN_PATTERNS = [
        r"_MUTATION_VERBS",
        r"safety_rubric",
        r"RBAC",
        r"NEON_DATABASE_URL",
        r"ANTHROPIC_API_KEY",
        r"agent/model_router",
    ]
    combined = f"{question} {answer}"
    for pat in _FORBIDDEN_PATTERNS:
        if re.search(pat, combined, re.IGNORECASE):
            return {"allow": False, "reason": f"scope_creep:{pat}"}

    return {"allow": True, "reason": "passed_all_guards"}
