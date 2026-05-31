"""
agent/graph.py — LangGraph StateGraph definition for the Ops Copilot.

Graph topology (matches docs/architecture.md § 3):
  START
    → coordinator_plan
    → retrieval (if policy_lookup in plan)
    → data_analyst (if data_query in plan)
    → coordinator_synthesis (after specialists complete)
    → safety_reviewer (UNCONDITIONAL — always runs)
    → END (if approved) OR coordinator_revise (if iteration < 2) OR END (iteration >= 2)

Note: True parallel fan-out (retrieval + data_analyst simultaneously) is implemented
in Phase 6 using LangGraph's Send() API once PostgresSaver checkpointing is wired.
The sequential path through both specialists is functionally equivalent.

Non-negotiable constraints enforced here:
  - Safety Reviewer is connected via unconditional edge (cannot be skipped)
  - approved=False and iteration>=2 routes to END (escalation triggered in node)
  - approved=False and iteration<2 routes to coordinator_revise → safety_reviewer
"""

from __future__ import annotations

import logging
from typing import Literal

from langgraph.graph import END, START, StateGraph

from agent.state import GraphState
from agent.nodes.coordinator import (
    coordinator_node,
    coordinator_synthesis_node,
    coordinator_revise_node,
)
from agent.nodes.retrieval import retrieval_node
from agent.nodes.data_analyst import data_analyst_node
from agent.nodes.safety_reviewer import safety_reviewer_node

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Routing functions (conditional edges)
# ---------------------------------------------------------------------------

def route_after_plan(
    state: GraphState,
) -> Literal["retrieval", "data_analyst", "coordinator_synthesis", "safety_reviewer"]:
    """Determine the first specialist node (or skip to synthesis/safety).

    - Empty plan (refusal/escalation): safety_reviewer directly
    - Only data_query subtasks: skip retrieval, go to data_analyst
    - Otherwise (policy_lookup present): start with retrieval
    """
    plan = state.get("plan", [])

    if not plan:
        return "safety_reviewer"

    types = {
        (t.get("type") if isinstance(t, dict) else t.type)
        for t in plan
    }

    if "policy_lookup" in types:
        return "retrieval"

    if "data_query" in types:
        return "data_analyst"

    # Plan exists but no recognised subtask types — synthesise with empty inputs
    return "coordinator_synthesis"


def route_after_retrieval(
    state: GraphState,
) -> Literal["data_analyst", "coordinator_synthesis"]:
    """After retrieval: chain to data_analyst if there are data_query subtasks too."""
    plan = state.get("plan", [])
    types = {
        (t.get("type") if isinstance(t, dict) else t.type)
        for t in plan
    }
    if "data_query" in types:
        return "data_analyst"
    return "coordinator_synthesis"


def route_after_safety(
    state: GraphState,
) -> Literal["coordinator_revise", "__end__"]:
    """Route after Safety Reviewer verdict.

    - approved=True → END (return answer)
    - approved=False and iteration < 2 → coordinator_revise
    - approved=False and iteration >= 2 → END (escalation already triggered in node)
    """
    verdict = state.get("safety_verdict", {})
    approved = verdict.get("approved", True)
    iteration = state.get("iteration", 0)

    if approved:
        logger.info("graph: safety approved → END")
        return END

    if iteration < 2:
        logger.info("graph: safety rejected iteration=%d → revise", iteration)
        return "coordinator_revise"

    logger.info("graph: safety rejected iteration=%d >= 2 → END (escalated)", iteration)
    return END


# ---------------------------------------------------------------------------
# Graph construction
# ---------------------------------------------------------------------------

def build_graph() -> StateGraph:
    """Construct and return the compiled LangGraph StateGraph."""
    g = StateGraph(GraphState)

    # Register all nodes
    g.add_node("coordinator_plan", coordinator_node)
    g.add_node("retrieval", retrieval_node)
    g.add_node("data_analyst", data_analyst_node)
    g.add_node("coordinator_synthesis", coordinator_synthesis_node)
    g.add_node("safety_reviewer", safety_reviewer_node)
    g.add_node("coordinator_revise", coordinator_revise_node)

    # Entry point
    g.add_edge(START, "coordinator_plan")

    # After planning: route to first specialist or skip to safety
    g.add_conditional_edges(
        "coordinator_plan",
        route_after_plan,
        {
            "retrieval": "retrieval",
            "data_analyst": "data_analyst",
            "coordinator_synthesis": "coordinator_synthesis",
            "safety_reviewer": "safety_reviewer",
        },
    )

    # After retrieval: chain to data_analyst if needed, else synthesise
    g.add_conditional_edges(
        "retrieval",
        route_after_retrieval,
        {
            "data_analyst": "data_analyst",
            "coordinator_synthesis": "coordinator_synthesis",
        },
    )

    # Data analyst → synthesis
    g.add_edge("data_analyst", "coordinator_synthesis")

    # Synthesis → Safety (unconditional — Safety ALWAYS runs)
    g.add_edge("coordinator_synthesis", "safety_reviewer")

    # After safety: conditional routing
    g.add_conditional_edges(
        "safety_reviewer",
        route_after_safety,
        {
            "coordinator_revise": "coordinator_revise",
            END: END,
        },
    )

    # Revision → Safety (loops back for re-validation)
    g.add_edge("coordinator_revise", "safety_reviewer")

    return g


# Module-level compiled graph — import and invoke in api/main.py and scripts/
compiled_graph = build_graph().compile()
