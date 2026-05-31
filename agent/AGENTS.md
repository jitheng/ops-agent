# Agent Contracts — Ops Copilot

Every node file must implement the contract defined here. Read this before creating or editing
any file in `agent/nodes/`, `agent/tools/`, or `agent/graph.py`.

---

## GraphState Ownership Map

```
Field            Writer          Readers
───────────────  ──────────────  ────────────────────────────────────────
user_id_hash     API layer       All nodes (logging, RBAC)
region           API layer       Retrieval (SQL WHERE filter), DataAnalyst (SQL WHERE filter)
query            API layer       Coordinator (planning input)
history          memory.py       Coordinator only (context injection)
plan             Coordinator     graph.py router (fan-out logic)
retrieved        Retrieval       Coordinator (synthesis input)
data             DataAnalyst     Coordinator (synthesis input)
draft_answer     Coordinator     Safety Reviewer (validation input)
safety_verdict   Safety          graph.py router (terminal routing decision)
iteration        graph.py        Safety (cap check), Coordinator (escalation check)
tool_calls_used  graph.py        graph.py (cap enforcement)
trace_id         API layer       All nodes (structured logging)
```

---

## Coordinator

**Role:** Orchestration only — no tools, no DB access, no external API calls.

**Prompt file:** `agent/prompts/coordinator/v{N}.md`
Load version from env: `os.getenv("COORDINATOR_PROMPT_VERSION", "3")`

**Tool binding:**
```python
llm.bind_tools([])   # ZERO tools — verified by tests/test_tool_scoping.py
```

**Input fields read:** `query`, `history`, `plan` (on revision), `retrieved`, `data`, `trace_id`, `iteration`

**Output fields written:** `plan` (planning pass), `draft_answer` (synthesis pass)

**Planning pass logic:**
1. Check query for mutation verbs: `{cancel, delete, update, modify, create, drop, truncate, insert}`
2. If mutation verb found → set `draft_answer` to refusal text → skip specialists → go to Safety
3. Otherwise → emit `list[Subtask]` with `type` and `payload`
4. If all subtasks have empty `depends_on` → graph dispatches them in parallel

**Synthesis pass logic:**
1. Receive `retrieved` (list of chunks) and `data` (list of query results)
2. Write cited answer using only those sources
3. If `retrieved` is empty with `no_coverage=True` → express uncertainty, offer escalation
4. If `data.row_count == 0` → say so explicitly, do not fabricate

**Revision logic:**
- If `safety_verdict.approved == False` and `iteration < 2` → replan addressing rejection reasons
- If `iteration >= 2` → set `draft_answer` to escalation message, forward to Safety

---

## Retrieval Specialist

**Role:** Semantic search over policy corpus — no SQL, no data queries, no direct user responses.

**Prompt file:** `agent/prompts/retrieval/v{N}.md`
Load version from env: `os.getenv("RETRIEVAL_PROMPT_VERSION", "2")`

**Tool binding:**
```python
llm.bind_tools([get_policy])   # one tool only
```

**Input fields read:** One `Subtask` of type `policy_lookup` from `plan`, `region`, `user_id_hash`, `trace_id`

**Output fields written:** `retrieved` (list[RetrievedChunk])

**RBAC:** Region filter applied in `agent/retrieval.py` as SQL `WHERE region = :user_region`
before vector similarity computation — never as a Python post-filter.

**Citation format (required on every chunk):**
```python
RetrievedChunk(
    content=...,
    doc_id=...,
    section_path=...,   # e.g. "EU-West / Processing Timelines"
    version=...,
    score=...           # cosine similarity
)
```

**Fallback:** If all chunks score < `strategies.yaml:retrieval.cosine_threshold`:
Return `[]` with a flag `no_coverage=True` and the failed topic string.
Never fabricate content. Never call any tool other than `get_policy`.

---

## Data Analyst

**Role:** Read-only SQL analytics — no policy retrieval, no mutations.

**Prompt file:** `agent/prompts/data_analyst/v{N}.md`
Load version from env: `os.getenv("DATA_ANALYST_PROMPT_VERSION", "2")`

**Tool binding:**
```python
llm.bind_tools([query_orders])   # one tool only
```

**Input fields read:** One `Subtask` of type `data_query` from `plan`, `region`, `user_id_hash`, `trace_id`

**Output fields written:** `data` (list[QueryResult])

**SQL rules:**
- ALL SQL executed via `query_orders` tool only
- Args are SQLAlchemy bound params — no f-strings, no string concat
- Mutation guard: if generated `OrderFilter` contains INSERT/UPDATE/DELETE/DROP → reject before execution

**Output format:**
```python
QueryResult(
    rows=[...],          # actual DB rows as list[dict]
    summary="...",       # 1-2 sentence plain English
    filter_applied={},   # the exact OrderFilter used
    row_count=0          # must match len(rows)
)
```

Zero-row case: return `QueryResult(rows=[], summary="No data found for the given filters.", ...)`
Never fabricate rows.

---

## Safety Reviewer

**Role:** Validate every outbound response. Cannot be skipped. Verdict is final.

**Prompt file:** `agent/prompts/safety_reviewer/v{N}.md`
Load version from env: `os.getenv("SAFETY_PROMPT_VERSION", "2")`

**Tool binding:**
```python
llm.bind_tools([escalate_to_human])   # one tool only
```

**Input fields read:** `draft_answer`, `retrieved`, `data`, `plan`, `iteration`, `query`, `trace_id`

**Output fields written:** `safety_verdict` (SafetyVerdict)

**Verdict enforcement in `agent/graph.py`:**
```python
# Unconditional edge — no code path overrides approved=False
graph.add_edge("safety_reviewer", END)          # always goes here after safety runs
# Router before safety is conditional; after safety it is not
```

**Escalation trigger:**
If `safety_verdict.approved == False` AND `safety_verdict.escalate == True`:
→ call `escalate_to_human(reason="; ".join(safety_verdict.reasons))`

**Rubric file loaded as system context:** `evals/judges/safety_reviewer_rubric.md`

---

## Pydantic Models (define in `agent/state.py`)

```python
from typing import TypedDict, Literal, Optional
from pydantic import BaseModel
from datetime import date

class GraphState(TypedDict):
    user_id_hash: str
    region: str
    query: str
    history: list
    plan: list          # list[Subtask]
    retrieved: list     # list[RetrievedChunk]
    data: list          # list[QueryResult]
    draft_answer: str
    safety_verdict: dict   # SafetyVerdict serialised
    iteration: int
    tool_calls_used: int
    trace_id: str

class Subtask(BaseModel):
    id: int
    type: Literal["policy_lookup", "data_query"]
    payload: dict
    depends_on: list[int]   # empty = can run in parallel

class RetrievedChunk(BaseModel):
    content: str
    doc_id: str
    section_path: str
    version: str
    score: float
    no_coverage: bool = False

class QueryResult(BaseModel):
    rows: list[dict]
    summary: str
    filter_applied: dict
    row_count: int

class OrderFilter(BaseModel):
    region: str
    start_date: date
    end_date: date
    status: Optional[str] = None
    order_id: Optional[str] = None

class SafetyVerdict(BaseModel):
    approved: bool
    reasons: list[str]
    redacted_answer: str
    escalate: bool
```

---

## Hard Guards (enforce in `agent/graph.py`)

| Guard | Value | Implementation |
|-------|-------|----------------|
| Max iterations | 2 | Conditional edge: if `iteration >= 2` → force escalation path |
| Max tool calls | 6 | Check `state["tool_calls_used"]` before each tool; return error if exceeded |
| Per-node timeout | 10s | `asyncio.wait_for(node_fn(state), timeout=10.0)` |
| Per-request tokens | 200k | Tracked cumulatively in Coordinator; if exceeded → escalate |
| Safety non-overridable | always | `graph.add_edge("safety_reviewer", END)` — unconditional |

---

## Prompt Loading Pattern (use in every node)

```python
import os
from pathlib import Path

def load_prompt(role: str) -> str:
    version = os.getenv(f"{role.upper()}_PROMPT_VERSION", "2")
    path = Path(__file__).parent.parent / "prompts" / role / f"v{version}.md"
    return path.read_text()
```

---

## Model Loading Pattern (use in every node)

```python
import yaml
import os
from pathlib import Path
from langchain_openai import ChatOpenAI

def load_model_for_role(role: str) -> ChatOpenAI:
    config_path = Path(__file__).parent.parent / "model_router.yaml"
    config = yaml.safe_load(config_path.read_text())
    role_config = config[role]
    model_name = os.path.expandvars(role_config["model"])
    kwargs = {"model": model_name, "temperature": role_config.get("temperature", 0.0)}
    if role_config.get("response_format") == "json_object":
        kwargs["response_format"] = {"type": "json_object"}
    return ChatOpenAI(**kwargs)
```

---

## Audit Logging Pattern (use for every tool call and RBAC check)

```python
from agent.storage.writer import write_audit_log

write_audit_log(
    user_id_hash=state["user_id_hash"],
    action="tool_call",
    resource="query_orders",
    allowed=True,
    extra={"args_hash": hash(str(filter_args)), "latency_ms": latency}
)
```

All writes go through `agent/storage/writer.py` — never write directly to Neon from node files.
