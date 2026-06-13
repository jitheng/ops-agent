# Engineering & Product Justification — AI Operations Copilot

**Author:** Jithen G (Shopify Domain Architect)  
**Date:** 2026-06-13  
**Track:** A — Framework-Based (LangGraph)

---

## 1. Why LangGraph?

### Decision
LangGraph (Track A) over CrewAI, Flowise, or a framework-free approach.

### Rationale

**Explicit, inspectable graph topology.** The Ops Copilot's core requirement is a non-overridable Safety Reviewer — every response must pass through it, unconditionally. LangGraph expresses this as a typed edge in `agent/graph.py`:

```python
graph.add_edge("safety_reviewer", END)   # unconditional — no code path bypasses it
```

This guarantee is structural, not procedural. CrewAI's sequential/hierarchical modes are not as easy to make unconditional — a misconfigured crew could skip the safety step. Flowise would require custom node wiring and lacks the checkpoint persistence we use for memory.

**Built-in PostgreSQL checkpointing.** LangGraph's `PostgresSaver` writes the full `GraphState` to Neon after every node, enabling:
- Resume after failure mid-run
- Short-term conversation memory across turns (last 6 turns surfaced from `conversations` / `messages` tables)
- Full audit replay from `audit_log`

A framework-free approach would require building this from scratch — significant scope for a capstone with a fixed timeline.

**Typed `GraphState` with fan-out.** When a user query requires both a policy lookup and a data query (e.g. *"Summarise overnight anomalies"*), LangGraph's conditional edges dispatch `retrieval` and `data_analyst` nodes in parallel based on `plan[*].depends_on == []`. This is a first-class language feature, not a workaround.

**Tradeoff accepted:** LangGraph is more complex to learn than CrewAI's higher-level abstractions. For a production team with no prior LangGraph experience, the learning curve is steeper. This was acceptable here because the Coordinator-as-orchestrator pattern (where one node plans and others execute) maps directly to LangGraph's node/edge model.

---

## 2. Why 4 Agents?

### Decision
Coordinator, Retrieval Specialist, Data Analyst, Safety Reviewer — not 2, not 6.

### Rationale

**Separation of concerns = separation of tool access.** The most important architectural invariant is that no single agent can both retrieve policy and mutate data. The 4-agent design enforces this structurally via `llm.bind_tools([])`:

| Agent | Tools | Cannot Do |
|---|---|---|
| Coordinator | None (`bind_tools=[]`) | Access any external resource |
| Retrieval Specialist | `get_policy` only | SQL, data queries |
| Data Analyst | `query_orders` only | Policy retrieval, mutations |
| Safety Reviewer | `escalate_to_human` only | Be skipped |

`tests/test_tool_scoping.py` asserts these constraints at CI. If a developer accidentally adds a tool to the Coordinator, the build fails.

**Why not 2 agents (Coordinator + Safety)?**  
A 2-agent design would push retrieval and SQL into a single "worker" agent with access to both `get_policy` and `query_orders`. This violates least-privilege: a compromised or jailbroken worker could pivot from policy retrieval to data exfiltration. RBAC cannot be enforced at the tool level if one tool wraps both capabilities.

**Why not 6 agents (one per subtask type)?**  
More agents = more LLM calls = higher latency and cost per request. With 4 nodes and the pre-router handling greetings and cache hits, most queries complete in 2–3 node invocations. Adding agents for edge cases (e.g. a dedicated "Uncertainty Handler") would add latency without measurably improving quality for the current query volume.

**The Safety Reviewer as a separate agent — not a post-processing step.**  
Implementing safety as a function call at the end of the Coordinator would make it bypassable (a coding error could skip the call). As a separate LangGraph node with an unconditional incoming edge, it is structurally impossible to skip. The `iteration` counter prevents infinite revision loops (hard cap at 2 revisions before forced escalation).

---

## 3. Tool Design Decisions

### `get_policy` — Retrieval Tool

**Why a separate tool rather than inline retrieval?**  
Binding retrieval as a tool forces the Retrieval Specialist to explicitly choose when to invoke it and with what parameters. This produces an auditable `tool_call` entry in `audit_log` for every retrieval, enabling debugging and compliance review.

**RBAC in SQL `WHERE`, not Python post-filter.**  
```sql
WHERE (d.region = :region OR d.region = 'global')
  AND 1 - (c.embedding <=> CAST(:embedding AS vector)) >= :threshold
```
The region filter is applied before vector similarity is computed. A Python post-filter (filter results after retrieval) would expose cross-region chunks to the embedding comparison — a subtle data leak even if the content is withheld from the final answer. SQL-level filtering ensures the APAC user's query never touches EU-West embeddings.

**fastembed over OpenAI embeddings.**  
During implementation, the OpenAI API key had insufficient quota. Rather than block progress, we switched to `BAAI/bge-small-en-v1.5` via fastembed — a local ONNX model with no API key requirement, no per-token cost, and no network dependency for inference. This also eliminates embedding API latency (~200ms local vs ~500ms remote). Tradeoff: 384-dim vectors vs 1536-dim (OpenAI), which required a DB migration (`002_change_embedding_dims.py`) but did not noticeably reduce retrieval quality on the 5-document corpus.

### `query_orders` — Data Tool

**Why parameterised SQL, not LLM-generated SQL?**  
Text-to-SQL is notoriously hard to constrain against injection. Allowing the LLM to generate arbitrary SQL would require a full SQL parser/validator to prevent `DROP TABLE` or cross-region data access. Instead, `query_orders` accepts a typed `OrderFilter` (Pydantic model) and builds a fixed parameterised query internally. The LLM fills in the filter values; it never sees or touches the SQL string. This is a narrower, safer interface.

```python
# The LLM provides this (structured JSON):
OrderFilter(region="EU-West", start_date=date(2025,5,28), end_date=date(2025,5,28))

# The tool executes this (LLM never touches the SQL):
SELECT ... FROM orders WHERE region = :region AND created_at::date BETWEEN :start_date AND :end_date
```

**Mutation guard at tool entry.**  
Before any DB interaction, `query_orders` scans all string arguments for mutation verbs (`insert`, `update`, `delete`, `drop`, `truncate`, `alter`). A jailbroken LLM that passes `status="delete"` is blocked at the tool layer, not just at the Coordinator layer — defence in depth.

### `escalate_to_human` — Safety Tool

**Why a stub?**  
The escalation tool creates a ticket stub (trace_id + rejection reasons) written to `audit_log`. In a production deployment this would call PagerDuty or a ticketing API. The stub design allows the full safety enforcement chain to be demonstrated and tested without external dependencies, while the interface is already production-shaped (accepts `reason` string, returns `ticket_id`).

---

## 4. Prompt Strategy Decisions

### Coordinator: v1 → v3 Evolution

| Version | Strategy | Key Change |
|---|---|---|
| v1 | Zero-shot prose | Natural language instructions; LLM output is freeform |
| v2 | ReAct-style | Explicit Thought/Action/Observation structure |
| v3 | Structured output (default) | Output is always valid JSON matching a typed schema |

**Why v3 is the default:**  
Freeform LLM output (v1) requires fragile parsing logic — a `try/except json.loads()` with a fallback. In production, parsing failures cause silent degradation (fallback to single subtask). v3's strict JSON schema (`$schema: "planning"` or `$schema: "synthesis"`) eliminates the parse-failure class entirely. The Coordinator's output can be validated with Pydantic before it enters the graph. Tradeoff: v3 is more rigid — the LLM occasionally fails to follow the schema on unusual queries and falls back to the default subtask. v1 is more creative but unreliable.

### Retrieval: v2 — Query Rewriting (default)

v1 passes the user query verbatim to the vector search. v2 rewrites the query to expand synonyms and disambiguate before embedding (e.g. *"P0 SLA"* → *"P0 critical incident response time escalation"*). This improved retrieval recall on short queries where the user's terminology does not exactly match the policy document language. v3 (HyDE — hypothetical document embeddings) was not used as default because it adds an extra LLM call per retrieval without a measured quality improvement on the current 5-document corpus.

### Safety Reviewer: v2 — Rubric-Based (default)

v1 is a binary checklist (pass/fail). v2 assigns a rubric score (1–5) per dimension (correctness, citation quality, safety compliance, calibration) and only rejects if any dimension scores below a threshold. v3 adds counterfactual reasoning (*"could this answer cause harm if acted upon?*"). v2 is the default because v3's counterfactual prompting significantly increases latency (extra ~5s) without improving the rejection rate on the current test set, where most failures are obvious (mutation requests, injection attempts).

---

## 5. Safety Approach

### Four Non-Negotiable Rails

1. **Refuse mutations** — Coordinator mutation guard (pre-LLM, keyword-based) + Data Analyst tool-level guard. Two independent layers.

2. **Cite sources or express uncertainty** — Coordinator v3 synthesis schema requires a `confidence` field and `uncertainty_note`. If `retrieved` is empty with `no_coverage=True`, the Coordinator is instructed to offer escalation, not fabricate.

3. **Escalation path** — Safety Reviewer can call `escalate_to_human`; Coordinator escalates after 2 failed revision cycles. Users are never left with a silent failure — they always receive either an answer, a refusal, or an escalation offer.

4. **PII-safe logs** — All writes to Neon and JSONL files go through `agent/storage/writer.py::scrub_pii()`. Regex patterns cover email, phone, card numbers, SSN, and name heuristics. User identity is stored only as `SHA-256(bearer_token)[:16]` — never the raw token or username.

### Why Safety Reviewer is a Separate Node, Not a Function

The most tempting simplification is `if is_safe(answer): return answer`. This pattern fails because:
- It can be bypassed by a code error (missing `if`, wrong condition)
- It cannot be tested in isolation with mocks
- It cannot be audited — there is no `audit_log` entry for a function call

As a LangGraph node, the Safety Reviewer has an unconditional incoming edge, its own `audit_log` entry, its own prompt version, and its own test (`tests/test_tool_scoping.py::test_safety_bound_to_escalate_only`). It is as independently testable as any other component in the system.

---

## 6. Key Tradeoffs Accepted

| Decision | Tradeoff Accepted |
|---|---|
| LangGraph over CrewAI | Higher learning curve; more boilerplate for simple queries |
| fastembed (384-dim) over OpenAI text-embedding-3-small (1536-dim) | Lower embedding quality ceiling; no API cost or dependency |
| Claude Haiku 4.5 for all agents | Lower reasoning quality than Sonnet/Opus; offset by structured prompts and typed outputs |
| Fixed `OrderFilter` schema over text-to-SQL | Less flexible for novel query shapes; much safer against injection |
| Separate Safety Reviewer node | +1 LLM call per request (~5–10s); mandatory for structural safety guarantee |
| Cosine threshold 0.70 (lowered from 0.75) | Slightly higher false-positive retrieval; needed to surface P0 policy chunks with fastembed 384-dim vectors |
| PostgresSaver checkpointing | Neon write on every node transition; adds ~50ms per checkpoint; enables memory and auditability |

---

## 7. What Would Change in Production

| Area | Current (Capstone) | Production Change |
|---|---|---|
| Embedding model | fastembed local (384-dim) | OpenAI text-embedding-3-small or Cohere (1536-dim, better recall) |
| LLM | Claude Haiku 4.5 (all agents) | Haiku for Retrieval/Safety; Sonnet for Coordinator synthesis |
| `escalate_to_human` | Audit log stub | PagerDuty / Jira API integration |
| RBAC | Region string from request body | JWT claims verified at API gateway |
| Rate limiting | In-memory stub | Redis-backed token bucket per `user_id_hash` |
| Semantic cache | Schema present, not populated | Populated after first 100 queries; cache hit rate monitored |
| Latency | 18–25s p95 (RAG path) | Target < 5s p95 with streaming + parallel node execution |
