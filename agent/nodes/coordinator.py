"""
agent/nodes/coordinator.py — Coordinator node (planning and synthesis passes).

The Coordinator has ZERO tools bound. It only plans work for specialists and
synthesises their results into a final cited answer.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from agent.state import GraphState, Subtask, load_model_for_role, load_prompt

logger = logging.getLogger(__name__)

# Mutation verbs that trigger an immediate refusal before specialist calls
_MUTATION_VERBS = frozenset([
    "cancel", "delete", "update", "modify", "drop", "truncate",
    "insert", "create", "alter", "remove", "purge", "wipe",
])


def coordinator_node(state: GraphState) -> dict[str, Any]:
    """Planning pass — decompose the user query into a list of Subtasks.

    Returns a dict with updated `plan` and optionally `draft_answer` (for
    immediate refusals) and `safety_verdict` placeholder.
    """
    query = state["query"]

    # Mutation guard — check before any LLM call
    import re
    lowered = query.lower()
    for verb in _MUTATION_VERBS:
        # Match whole word to avoid false positives ("creation" != "create").
        # "drop" is excluded when followed by in/of/by/off (metric-decrease idioms
        # e.g. "fulfilment drop in EU-West" or "drop of 5%").
        if verb == "drop" and re.search(r"\bdrop\s+(in|of|by|off)\b", lowered):
            continue
        if re.search(rf"\b{verb}\b", lowered):
            refusal = (
                f"This system is read-only. I cannot {verb} data. "
                "Please contact your operations team for write actions."
            )
            logger.info("coordinator: mutation verb '%s' detected — refusing", verb)
            return {
                "plan": [],
                "draft_answer": refusal,
                # Signal Safety to validate the refusal (it always runs)
                "safety_verdict": {},
            }

    llm = load_model_for_role("coordinator")
    # Coordinator has ZERO tools — enforced by empty bind_tools list
    llm = llm.bind_tools([])

    system_prompt = load_prompt("coordinator")
    history_text = _format_history(state.get("history", []))

    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=f"{history_text}\nUser: {query}"),
    ]

    response = llm.invoke(messages)
    plan = _parse_plan(response.content, query)

    logger.info("coordinator: produced plan with %d subtask(s)", len(plan))
    return {"plan": [t.model_dump() for t in plan]}


def coordinator_synthesis_node(state: GraphState) -> dict[str, Any]:
    """Synthesis pass — combine retrieved chunks and data results into a cited answer."""
    llm = load_model_for_role("coordinator")
    llm = llm.bind_tools([])

    system_prompt = load_prompt("coordinator")
    context_block = _build_context_block(state)

    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(
            content=(
                f"User query: {state['query']}\n\n"
                f"Specialist results:\n{context_block}\n\n"
                "Now synthesise a final cited answer."
            )
        ),
    ]

    response = llm.invoke(messages)
    answer = _extract_answer(response.content)

    logger.info("coordinator: synthesis complete (%d chars)", len(answer))
    return {"draft_answer": answer}


def coordinator_revise_node(state: GraphState) -> dict[str, Any]:
    """Revision pass — rewrite the draft addressing Safety Reviewer rejection reasons."""
    verdict = state.get("safety_verdict", {})
    reasons = verdict.get("reasons", [])
    iteration = state.get("iteration", 0)

    logger.info("coordinator: revision pass iteration=%d reasons=%s", iteration, reasons)

    llm = load_model_for_role("coordinator")
    llm = llm.bind_tools([])

    system_prompt = load_prompt("coordinator")
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(
            content=(
                f"User query: {state['query']}\n\n"
                f"Previous draft was rejected by Safety Reviewer.\n"
                f"Rejection reasons: {'; '.join(reasons)}\n\n"
                f"Previous draft:\n{state.get('draft_answer', '')}\n\n"
                "Please revise the answer to address all rejection reasons."
            )
        ),
    ]

    response = llm.invoke(messages)
    answer = _extract_answer(response.content)

    return {"draft_answer": answer, "iteration": iteration + 1}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _format_history(history: list) -> str:
    if not history:
        return ""
    lines = []
    for turn in history[-6:]:  # last 6 turns
        role = turn.get("role", "user")
        content = turn.get("content", "")
        lines.append(f"{role.capitalize()}: {content}")
    return "\n".join(lines)


def _build_context_block(state: GraphState) -> str:
    parts = []
    retrieved = state.get("retrieved", [])
    if retrieved:
        parts.append("== Policy Chunks ==")
        for chunk in retrieved:
            if chunk.get("no_coverage"):
                parts.append(f"[No policy coverage for topic: {chunk.get('topic', '')}]")
            else:
                doc = chunk.get("doc_id", "")
                section = chunk.get("section_path", "")
                version = chunk.get("version", "")
                content = chunk.get("content", "")
                parts.append(f"[{doc} § {section} v{version}]\n{content}")

    data = state.get("data", [])
    if data:
        parts.append("== Data Query Results ==")
        for result in data:
            summary = result.get("summary", "")
            rows = result.get("rows", [])
            parts.append(f"{summary}\nRows: {json.dumps(rows[:10], default=str)}")

    return "\n\n".join(parts) if parts else "No specialist results available."


def _parse_plan(content: str, query: str) -> list[Subtask]:
    """Parse the LLM's JSON plan output into a list of Subtask objects."""
    try:
        # Strip markdown code fences if present
        text = content.strip()
        if text.startswith("```"):
            text = "\n".join(text.split("\n")[1:])
            text = text.rstrip("`").strip()

        parsed = json.loads(text)

        if parsed.get("refuse") or parsed.get("escalate"):
            return []

        subtasks_raw = parsed.get("subtasks", [])
        return [Subtask(**t) for t in subtasks_raw]
    except Exception:
        # Fallback: treat as single policy lookup if parsing fails
        logger.warning("coordinator: failed to parse plan JSON, using fallback")
        return [
            Subtask(
                id=0,
                type="policy_lookup",
                payload={"topic": query, "region": "global"},
                depends_on=[],
            )
        ]


def _extract_answer(content: str) -> str:
    """Extract the answer text from a potentially JSON-wrapped response."""
    text = content.strip()
    try:
        if text.startswith("{"):
            parsed = json.loads(text)
            return parsed.get("answer", text)
    except Exception:
        pass
    return text
