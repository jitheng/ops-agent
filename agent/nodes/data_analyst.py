"""
agent/nodes/data_analyst.py — Data Analyst node.

Bound exclusively to query_orders. All SQL is parameterised inside the tool.
No mutations, no cross-region queries.
"""

from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from agent.state import GraphState, Subtask, load_model_for_role, load_prompt
from agent.tools.query_orders import query_orders

logger = logging.getLogger(__name__)


def data_analyst_node(state: GraphState) -> dict[str, Any]:
    """Execute SQL analytics for all data_query subtasks in the plan.

    Returns updated `data` list and increments `tool_calls_used`.
    """
    plan = state.get("plan", [])
    data_tasks = [
        Subtask(**t) if isinstance(t, dict) else t
        for t in plan
        if (t.get("type") if isinstance(t, dict) else t.type) == "data_query"
    ]

    if not data_tasks:
        logger.info("data_analyst: no data_query subtasks in plan")
        return {"data": []}

    llm = load_model_for_role("data_analyst")
    llm = llm.bind_tools([query_orders])

    system_prompt = load_prompt("data_analyst")
    all_results: list[dict] = []
    tool_calls = state.get("tool_calls_used", 0)

    for subtask in data_tasks:
        if tool_calls >= 6:
            logger.warning("data_analyst: tool call cap reached")
            break

        payload = subtask.payload if isinstance(subtask.payload, dict) else {}
        region = payload.get("region", state.get("region", "global"))

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(
                content=(
                    f"Execute a data query for: {state['query']}\n"
                    f"Region: {region}\n"
                    f"Subtask payload: {payload}"
                )
            ),
        ]

        response = llm.invoke(messages)
        results = _execute_tool_calls(response, state, region)
        all_results.extend(results)
        tool_calls += 1

    logger.info("data_analyst: returning %d result sets", len(all_results))
    return {"data": all_results, "tool_calls_used": tool_calls}


def _execute_tool_calls(response, state: GraphState, region: str) -> list[dict]:
    """Execute any tool_calls in the LLM response and return QueryResult dicts."""
    results: list[dict] = []

    if hasattr(response, "tool_calls") and response.tool_calls:
        for tc in response.tool_calls:
            args = tc.get("args", {})
            args.setdefault("user_id_hash", state.get("user_id_hash", ""))
            args.setdefault("trace_id", state.get("trace_id", ""))
            # Enforce region from RBAC — model cannot override
            args["region"] = region
            result = query_orders.invoke(args)
            if isinstance(result, dict):
                results.append(result)
    else:
        # Fallback: call with default date range (last 7 days)
        from datetime import date, timedelta
        today = date.today()
        result = query_orders.invoke({
            "region": region,
            "start_date": str(today - timedelta(days=7)),
            "end_date": str(today),
            "user_id_hash": state.get("user_id_hash", ""),
            "trace_id": state.get("trace_id", ""),
        })
        if isinstance(result, dict):
            results.append(result)

    return results
