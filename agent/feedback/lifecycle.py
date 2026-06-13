"""
agent/feedback/lifecycle.py — Resolution state machine for query-response pairs.

Each query-response pair moves through:
  PENDING → ANSWERED → [REPHRASED | ACCEPTED | ABANDONED]
                                ↓
                          REVIEWED (human via escalate_to_human stub)
                                ↓
                       PROMOTED | REJECTED

State transitions are driven by signals captured in signals.py.
Promoted exemplars are written to the Neon approved_exemplars table.
"""
from __future__ import annotations

from enum import Enum
from typing import Optional


class ResolutionState(str, Enum):
    PENDING = "pending"
    ANSWERED = "answered"
    REPHRASED = "rephrased"
    ACCEPTED = "accepted"
    ABANDONED = "abandoned"
    REVIEWED = "reviewed"
    PROMOTED = "promoted"
    REJECTED = "rejected"


_PROMOTION_SCORE_THRESHOLD = 0.4   # net signal weight needed to queue for review
_REJECTION_SCORE_THRESHOLD = -0.5  # net signal weight triggering automatic rejection


class ResolutionRecord:
    """Tracks the lifecycle of a single query-response pair."""

    def __init__(self, trace_id: str, user_id_hash: str, question: str, answer: str):
        self.trace_id = trace_id
        self.user_id_hash = user_id_hash
        self.question = question
        self.answer = answer
        self.state = ResolutionState.PENDING
        self.cumulative_weight: float = 0.0
        self.signals: list[dict] = []

    def transition(self, signal: dict) -> ResolutionState:
        """Apply a signal and advance state if threshold is reached.

        Returns the new state after the transition.
        """
        if signal.get("captured"):
            self.signals.append(signal)
            self.cumulative_weight += signal.get("weight", 0.0)

        if self.state == ResolutionState.PENDING:
            self.state = ResolutionState.ANSWERED

        elif self.state == ResolutionState.ANSWERED:
            sig_type = signal.get("signal_type")
            if sig_type in ("rephrase", "re_ask"):
                self.state = ResolutionState.REPHRASED
            elif sig_type == "follow_up_accepted":
                self.state = ResolutionState.ACCEPTED
            elif sig_type == "abandon":
                self.state = ResolutionState.ABANDONED

        # Check if score thresholds are met for promotion/rejection queue
        if self.cumulative_weight >= _PROMOTION_SCORE_THRESHOLD:
            self.state = ResolutionState.REVIEWED
        elif self.cumulative_weight <= _REJECTION_SCORE_THRESHOLD:
            self.state = ResolutionState.REJECTED

        return self.state

    def promote(self) -> dict:
        """Mark record as promoted and return exemplar dict for storage."""
        self.state = ResolutionState.PROMOTED
        return {
            "trace_id": self.trace_id,
            "question": self.question,
            "answer": self.answer,
            "cumulative_weight": self.cumulative_weight,
            "signal_count": len(self.signals),
        }

    def reject(self) -> None:
        """Mark record as rejected."""
        self.state = ResolutionState.REJECTED
