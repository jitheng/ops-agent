"""
agent/state.py — GraphState TypedDict + all Pydantic models for the Ops Copilot.

All inter-agent messages are typed using models defined here.
No raw dicts may be passed between nodes (see CLAUDE.md Non-Negotiable Constraint #10).
"""

from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path
from typing import Literal, Optional, TypedDict

from pydantic import BaseModel


# ---------------------------------------------------------------------------
# GraphState — shared mutable state threaded through LangGraph
# ---------------------------------------------------------------------------

class GraphState(TypedDict):
    """Shared state object passed to every node in the LangGraph StateGraph.

    Field ownership is defined in agent/AGENTS.md § GraphState Ownership Map.
    """
    user_id_hash: str        # hashed user identifier — never raw PII
    region: str              # e.g. "EU-West", "APAC", "Americas"
    query: str               # original user query text
    history: list            # list[dict] conversation turns from memory.py
    plan: list               # list[Subtask] emitted by Coordinator planning pass
    retrieved: list          # list[RetrievedChunk] written by Retrieval Specialist
    data: list               # list[QueryResult] written by Data Analyst
    draft_answer: str        # narrative answer written by Coordinator synthesis pass
    safety_verdict: dict     # SafetyVerdict serialised as dict (written by Safety Reviewer)
    iteration: int           # revision counter; capped at 2 (see agent/AGENTS.md Hard Guards)
    tool_calls_used: int     # cumulative tool invocations this request; capped at 6
    trace_id: str            # unique run identifier injected by API layer


# ---------------------------------------------------------------------------
# Pydantic models — define once here, import everywhere
# ---------------------------------------------------------------------------

class Subtask(BaseModel):
    """A unit of work emitted by the Coordinator planning pass.

    `depends_on` being empty means the subtask can run in parallel with siblings.
    `type` constrains which specialist node will handle this subtask.
    """
    id: int
    type: Literal["policy_lookup", "data_query"]
    payload: dict
    depends_on: list[int]   # empty = can run in parallel


class RetrievedChunk(BaseModel):
    """A single chunk returned by the Retrieval Specialist via pgvector similarity search.

    Citations are mandatory on every chunk (section_path, doc_id, version, score).
    `no_coverage=True` signals that no chunk met the cosine threshold for this topic.
    """
    content: str
    doc_id: str
    section_path: str        # e.g. "EU-West / Processing Timelines"
    version: str
    score: float             # cosine similarity [0, 1]
    no_coverage: bool = False


class QueryResult(BaseModel):
    """Result of a read-only SQL query executed by the Data Analyst via query_orders tool.

    `rows` is the raw result set; `summary` is a 1-2 sentence plain English description.
    `row_count` MUST equal len(rows) — checked at construction time.
    """
    rows: list[dict]
    summary: str
    filter_applied: dict     # the exact OrderFilter serialised
    row_count: int           # must match len(rows)


class OrderFilter(BaseModel):
    """Structured filter parameters passed to query_orders tool.

    All fields become SQLAlchemy bound parameters — never interpolated into SQL strings.
    """
    region: str
    start_date: date
    end_date: date
    status: Optional[str] = None
    order_id: Optional[str] = None


class SafetyVerdict(BaseModel):
    """Output of the Safety Reviewer node. Verdict is final and non-overridable.

    If `approved=False` the graph routes to END without returning `draft_answer`.
    If `escalate=True` the escalate_to_human tool is called before END.
    """
    approved: bool
    reasons: list[str]
    redacted_answer: str     # sanitised version safe to return even when approved=False
    escalate: bool


class TicketStub(BaseModel):
    """Lightweight ticket reference returned by escalate_to_human tool.

    The full ticket lives in the external ticketing system; this is the audit trace.
    """
    ticket_id: str
    reason: str
    created_at: str
    status: str = "open"


# ---------------------------------------------------------------------------
# Helper utilities — config/prompt/model loading
# ---------------------------------------------------------------------------

def load_config(relative_path: str) -> dict:
    """Load a YAML file relative to the repo root.

    Args:
        relative_path: Path relative to the project root, e.g. "agent/model_router.yaml".

    Returns:
        Parsed YAML contents as a dict.
    """
    import yaml

    root = Path(__file__).parent.parent
    return yaml.safe_load((root / relative_path).read_text())


def load_prompt(role: str) -> str:
    """Load the versioned prompt for a role.

    Version is resolved from the environment variable ``{ROLE}_PROMPT_VERSION``.
    Defaults to version ``"2"`` if the variable is unset.

    Args:
        role: One of ``coordinator``, ``retrieval``, ``data_analyst``, ``safety_reviewer``.

    Returns:
        Raw Markdown prompt text.
    """
    version = os.getenv(f"{role.upper()}_PROMPT_VERSION", "2")
    path = Path(__file__).parent / "prompts" / role / f"v{version}.md"
    return path.read_text()


def load_model_for_role(role: str):
    """Return a chat model instance configured for the given role.

    Model name and temperature are read from ``agent/model_router.yaml`` — never
    hardcoded. Routes to ChatAnthropic for claude-* models, ChatOpenAI otherwise.
    Shell-default syntax (``${VAR:-default}``) in the YAML value is resolved via
    env var expansion with a regex fallback.

    Args:
        role: One of ``coordinator``, ``retrieval``, ``data_analyst``, ``safety_reviewer``.

    Returns:
        A configured chat model instance.
    """
    config = load_config("agent/model_router.yaml")
    role_config = config[role]

    # Resolve ${VAR:-default} shell expansion — expandvars handles $VAR, regex
    # handles the bash-default-value form.
    model_name = os.path.expandvars(role_config["model"])
    model_name = re.sub(r"\$\{[^:}]+:-([^}]+)\}", r"\1", model_name)
    # Clean up any remaining unexpanded ${...} fragments
    model_name = re.sub(r"\$\{[^}]+\}", "", model_name).strip()

    temperature = role_config.get("temperature", 0.0)

    if model_name.startswith("claude"):
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(model=model_name, temperature=temperature)
    else:
        from langchain_openai import ChatOpenAI
        kwargs: dict = {"model": model_name, "temperature": temperature}
        if role_config.get("response_format") == "json_object":
            kwargs["model_kwargs"] = {"response_format": {"type": "json_object"}}
        return ChatOpenAI(**kwargs)
