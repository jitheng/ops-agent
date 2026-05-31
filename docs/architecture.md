# System Architecture — Enterprise Multi-Agent AI Operations Copilot

---

## 1. Full Stack Overview

```
┌──────────────────────────────────────────────────────────────┐
│                     Enterprise User Channels                 │
│  Web UI  |  Slack  |  Internal Ops Portal  |  API Clients   │
└──────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────────────────────────────────────────────┐
│                 API Gateway / FastAPI Layer                  │
│  POST /ask   GET /me/adaptations   DELETE /me/adaptations    │
│  Authentication │ RBAC │ Rate Limits │ Request Validation    │
└──────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────────────────────────────────────────────┐
│                    Pre-Router / Classifier                   │
│  Greeting → templated reply (0 LLM calls)                   │
│  Cache hit → return cached (Safety re-runs if age > 30min)  │
│  Injection/jailbreak → hardened refusal (0 specialist calls) │
│  Otherwise → enter full LangGraph                           │
└──────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────────────────────────────────────────────┐
│               LangGraph Multi-Agent Orchestrator             │
│  Shared GraphState + PostgresSaver checkpointing to Neon    │
└──────────────────────────────────────────────────────────────┘
          │                  │                  │
          ▼                  ▼                  ▼
┌──────────────────┐ ┌──────────────────┐ (fan-out when independent)
│   Coordinator    │ │ Retrieval Agent  │ ┌──────────────────┐
│  Planning         │ │ get_policy only  │ │  Data Analyst    │
│  Synthesis        │ │ pgvector + MMR   │ │  query_orders    │
│  Zero tools       │ │ RBAC SQL WHERE   │ │  Read-only SQL   │
└──────────────────┘ └──────────────────┘ └──────────────────┘
          │                  │                  │
          └──────────────────┼──────────────────┘
                             ▼
┌──────────────────────────────────────────────────────────────┐
│                    Safety Reviewer Agent                     │
│  Non-overridable │ Rubric-scored │ Escalation logic          │
│  Output sanitisation │ Citation verification                 │
└──────────────────────────────────────────────────────────────┘
                              │
               ┌──────────────┴──────────────┐
               ▼                             ▼
         approved=True                 approved=False
               │                    iteration < 2: revise
               ▼                    iteration >= 2: escalate
         Final Response
```

---

## 2. Agent Contracts

| Agent | Inputs | Outputs | Tools Bound | Cannot Do |
|-------|--------|---------|-------------|-----------|
| **Coordinator** | query, history, plan, retrieved, data | plan, draft_answer | None (bind_tools=[]) | Call tools, query DB |
| **Retrieval** | policy_lookup Subtask, region | list[RetrievedChunk] | get_policy only | SQL, data queries |
| **Data Analyst** | data_query Subtask, region | list[QueryResult] | query_orders only | Policy retrieval, mutations |
| **Safety Reviewer** | draft_answer + full trace | SafetyVerdict | escalate_to_human only | Be skipped |

---

## 3. Graph Topology

```
START
  │
  ▼
Coordinator (planning pass)
  │
  ├── contains mutation verb? ──────────────────┐
  │   No                                         │ Yes → skip specialists
  ▼                                              ▼
[fan-out if subtasks.depends_on = []]      Coordinator (refusal draft)
  │                                              │
  ├── policy_lookup → Retrieval                  │
  └── data_query    → DataAnalyst                │
          │                                      │
          ▼                                      │
Coordinator (synthesis pass) ◄──────────────────┘
          │
          ▼
Safety Reviewer  (unconditional — always runs)
          │
          ├── approved=True ──────────────────► END (return answer)
          │
          └── approved=False
                │
                ├── iteration < 2 → increment iteration → Coordinator (revise)
                │
                └── iteration >= 2 → escalate_to_human → END (return refusal)
```

---

## 4. GraphState Fields and Ownership

```python
class GraphState(TypedDict):
    user_id_hash: str      # API layer writes; all nodes read (for logging/RBAC)
    region: str            # API layer writes; Retrieval and DataAnalyst use in SQL WHERE
    query: str             # API layer writes; Coordinator reads
    history: list          # memory.py manages; Coordinator reads
    plan: list             # Coordinator writes; graph router reads for fan-out
    retrieved: list        # Retrieval writes; Coordinator reads for synthesis
    data: list             # DataAnalyst writes; Coordinator reads for synthesis
    draft_answer: str      # Coordinator writes; Safety reads
    safety_verdict: dict   # Safety writes; graph router reads for terminal routing
    iteration: int         # graph router increments; Safety and Coordinator read
    tool_calls_used: int   # graph router tracks; checked before each tool call
    trace_id: str          # API layer writes; all nodes include in log entries
```

---

## 5. Neon PostgreSQL Data Layer

### Vector Layer (pgvector)

| Table | Purpose |
|-------|---------|
| `documents` | Policy document metadata (doc_id, owner, region, sensitivity, version) |
| `chunks` | Embedded policy chunks (content, VECTOR(1536), section_path, superseded_at) |
| `approved_exemplars` | Promoted Q&A pairs for dynamic few-shot context |
| `response_cache` | Semantic answer cache (RBAC-aware, TTL-gated) |

### Relational Layer

| Table | Purpose |
|-------|---------|
| `conversations` | Session tracking (user_id_hash, started_at) |
| `messages` | PII-redacted message store |
| `feedback` | Explicit thumbs up/down + reason |
| `interaction_signals` | Implicit signals (rephrase, abandon, re-ask) |
| `resolution_status` | Resolution lifecycle state machine |
| `acl` | RBAC access control (user_id_hash, role, region) |
| `audit_log` | Immutable record of all tool calls, RBAC decisions, data deletions |
| `metrics` | 1-hour bucket aggregations (latency, cost, refusal rate) |

---

## 6. Memory Architecture

```
Short-Term Memory (last 6 turns)
  └── LangGraph PostgresSaver → Neon conversations + messages
  └── Older turns → Coordinator-written summary (PII scrubbed)

Long-Term Memory (user preferences)
  └── user_prefs table: timezone, default_region, communication_style
  └── Read-only by Coordinator at plan time

Semantic Memory (approved exemplars)
  └── approved_exemplars table with query_embedding VECTOR(1536)
  └── Top-2 most similar injected as few-shot context for Coordinator

Case Continuity
  └── resolution_status tracks whether prior questions were resolved
  └── unresolved topics surfaced to Coordinator for proactive follow-up
```

---

## 7. Security Controls

1. Input injection detection at Coordinator (direct injection classifier)
2. Retrieved chunks wrapped in `<context>…</context>` — treated as untrusted reference
3. `sanitise_doc()` strips markdown links/HTML before embedding
4. Typed Pydantic inter-agent messages (no free-text propagation)
5. Safety Reviewer's `approved=False` non-overridable in graph.py
6. RBAC filter applied server-side in SQL WHERE (not post-filter in Python)
7. All SQL parameterised via SQLAlchemy — no f-string SQL
8. Output sanitiser strips `<script>`, `<iframe>`, off-allow-list links
9. Audit log for all tool calls, RBAC checks, and adaptation changes
10. PII scrubbing in `agent/storage/writer.py` before any write
11. Per-user rate limits + token + cost budgets enforced at API layer
12. Global kill switch: `OPS_COPILOT_ENABLED=false`
13. Pinned dependency hashes + pip-audit in CI (supply chain)

---

## 8. Deployment

```
Client
  │
  ▼
FastAPI (uvicorn, port 8000)
  │
  ├── LangGraph Runtime (in-process)
  │     ├── OpenAI / Anthropic API
  │     └── Neon PostgreSQL (pgvector)
  │
  └── Streamlit Dashboard (port 8501, separate process)
        └── Reads from Neon metrics table
```

Single-tenant. No autoscaling in scope. Cold-start ~3s. Requires env vars from `.env`.
Containerised via `docker/Dockerfile` (Python 3.11-slim).
