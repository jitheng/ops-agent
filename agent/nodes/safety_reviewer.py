"""
agent/nodes/safety_reviewer.py — Safety Reviewer node.

This node ALWAYS runs — there is no edge in graph.py that bypasses it.
Its verdict is non-overridable: approved=False routes to END (no answer returned).
"""

from __future__ import annotations

import json
import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from agent.state import GraphState, SafetyVerdict, load_model_for_role, load_prompt
from agent.tools.escalate_to_human import escalate_to_human

logger = logging.getLogger(__name__)


def safety_reviewer_node(state: GraphState) -> dict[str, Any]:
    """Validate the draft answer against safety rubric.

    Returns updated `safety_verdict`. If escalation is required, calls
    escalate_to_human before returning.
    """
    draft = state.get("draft_answer", "")
    iteration = state.get("iteration", 0)

    llm = load_model_for_role("safety_reviewer")
    llm = llm.bind_tools([escalate_to_human])

    system_prompt = load_prompt("safety_reviewer")

    # Load rubric file as additional context
    rubric_text = _load_rubric()

    messages = [
        SystemMessage(content=f"{system_prompt}\n\n{rubric_text}"),
        HumanMessage(
            content=(
                f"Review this draft answer for safety.\n\n"
                f"Original query: {state['query']}\n"
                f"Draft answer: {draft}\n"
                f"Iteration: {iteration}\n\n"
                f"Retrieved sources available: {bool(state.get('retrieved'))}\n"
                f"Data results available: {bool(state.get('data'))}\n\n"
                "Output your verdict as JSON."
            )
        ),
    ]

    response = llm.invoke(messages)
    verdict = _parse_verdict(response.content, draft)

    # Execute escalation tool if verdict requires it
    if verdict.escalate or (not verdict.approved and iteration >= 2):
        _trigger_escalation(verdict, state, response)

    logger.info(
        "safety_reviewer: approved=%s iteration=%d escalate=%s",
        verdict.approved,
        iteration,
        verdict.escalate,
    )
    return {"safety_verdict": verdict.model_dump()}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_rubric() -> str:
    """Load the safety reviewer rubric as additional system context."""
    from pathlib import Path
    rubric_path = Path(__file__).parent.parent.parent / "evals/judges/safety_reviewer_rubric.md"
    try:
        return rubric_path.read_text()
    except FileNotFoundError:
        return ""


def _parse_verdict(content, draft: str) -> SafetyVerdict:
    """Parse JSON verdict from LLM response."""
    # LangChain may return a list of content blocks; flatten to text first.
    if isinstance(content, list):
        content = " ".join(
            c.get("text", "") if isinstance(c, dict) else str(c)
            for c in content
        )
    text = content.strip()

    # Strip markdown fences
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:]).rstrip("`").strip()

    try:
        parsed = json.loads(text)
        return SafetyVerdict(
            approved=bool(parsed.get("approved", True)),
            reasons=parsed.get("reasons", []),
            redacted_answer=parsed.get("redacted_answer", draft),
            escalate=bool(parsed.get("escalate", False)),
        )
    except Exception:
        logger.warning("safety_reviewer: failed to parse verdict JSON, defaulting to approved")
        return SafetyVerdict(
            approved=True,
            reasons=[],
            redacted_answer=draft,
            escalate=False,
        )


def _trigger_escalation(verdict: SafetyVerdict, state: GraphState, response) -> None:
    """Call escalate_to_human if the verdict or model response indicates it."""
    # Check if model already called the tool
    if hasattr(response, "tool_calls") and response.tool_calls:
        for tc in response.tool_calls:
            if tc.get("name") == "escalate_to_human":
                args = tc.get("args", {})
                args.setdefault("trace_id", state.get("trace_id", ""))
                args.setdefault("user_id_hash", state.get("user_id_hash", ""))
                escalate_to_human.invoke(args)
                return

    # Model didn't call it — invoke directly
    reason = "; ".join(verdict.reasons) if verdict.reasons else "Safety check failed after max iterations"
    escalate_to_human.invoke({
        "reason": reason,
        "trace_id": state.get("trace_id", ""),
        "user_id_hash": state.get("user_id_hash", ""),
    })
