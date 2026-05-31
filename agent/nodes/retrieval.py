"""
agent/nodes/retrieval.py — Retrieval Specialist node.

Bound exclusively to get_policy. RBAC filter is in the SQL WHERE clause
of the tool — never post-filtered here.
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from agent.state import GraphState, Subtask, load_model_for_role, load_prompt
from agent.tools.get_policy import get_policy

logger = logging.getLogger(__name__)


def retrieval_node(state: GraphState) -> dict[str, Any]:
    """Execute policy retrieval for all policy_lookup subtasks in the plan.

    Returns updated `retrieved` list and increments `tool_calls_used`.
    """
    plan = state.get("plan", [])
    policy_tasks = [
        Subtask(**t) if isinstance(t, dict) else t
        for t in plan
        if (t.get("type") if isinstance(t, dict) else t.type) == "policy_lookup"
    ]

    if not policy_tasks:
        logger.info("retrieval: no policy_lookup subtasks in plan")
        return {"retrieved": []}

    llm = load_model_for_role("retrieval")
    llm = llm.bind_tools([get_policy])

    system_prompt = load_prompt("retrieval")
    all_chunks: list[dict] = []
    tool_calls = state.get("tool_calls_used", 0)

    for subtask in policy_tasks:
        if tool_calls >= 6:
            logger.warning("retrieval: tool call cap reached")
            break

        payload = subtask.payload if isinstance(subtask.payload, dict) else {}
        topic = payload.get("topic", state["query"])
        region = payload.get("region", state.get("region", "global"))

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(
                content=f"Retrieve policy information about: {topic}\nRegion: {region}"
            ),
        ]

        response = llm.invoke(messages)

        # Execute tool calls from the model's response
        chunks = _execute_tool_calls(response, state)
        all_chunks.extend(chunks)
        tool_calls += 1

    logger.info("retrieval: returning %d chunks", len(all_chunks))
    return {"retrieved": all_chunks, "tool_calls_used": tool_calls}


def _execute_tool_calls(response, state: GraphState) -> list[dict]:
    """Execute any tool_calls in the LLM response and return chunks."""
    chunks: list[dict] = []

    # If the model used tool_calls, execute them
    if hasattr(response, "tool_calls") and response.tool_calls:
        for tc in response.tool_calls:
            args = tc.get("args", {})
            args.setdefault("user_id_hash", state.get("user_id_hash", ""))
            args.setdefault("trace_id", state.get("trace_id", ""))
            result = get_policy.invoke(args)
            if isinstance(result, list):
                chunks.extend(result)
            elif isinstance(result, dict):
                chunks.append(result)
    else:
        # Model produced prose — extract topic from state and call directly
        policy_tasks = [
            t for t in state.get("plan", [])
            if (t.get("type") if isinstance(t, dict) else getattr(t, "type", "")) == "policy_lookup"
        ]
        if policy_tasks:
            t = policy_tasks[0]
            payload = t.get("payload", {}) if isinstance(t, dict) else t.payload
            result = get_policy.invoke({
                "topic": payload.get("topic", state["query"]),
                "region": payload.get("region", state.get("region", "global")),
                "user_id_hash": state.get("user_id_hash", ""),
                "trace_id": state.get("trace_id", ""),
            })
            if isinstance(result, list):
                chunks.extend(result)

    return chunks
