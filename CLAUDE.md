# CLAUDE.md — Implementation Guide for Claude Code

## Project At a Glance

Enterprise read-only AI Operations Copilot for Shopify Ops Analysts. Four-agent LangGraph crew
(Coordinator, Retrieval Specialist, Data Analyst, Safety Reviewer) backed by Neon PostgreSQL +
pgvector, served via FastAPI, with a Streamlit observability dashboard.
Owner: Jithen (Shopify Domain Architect). Course: IITM Pravartak Agentic AI Capstone.
Submission: `Capstone_Project_Jithen.zip`

---

## Read These Before Writing Any Code (in this order)

1. `Capstone_Master_Plan.md`     — exhaustive 51KB spec: full Neon schema, acceptance tests, 17-day timeline, 5 deliverables
2. `Capstone_Plan_Outline.md`   — 17-day phase narrative with Phase 7.5 (closed feedback loop) detail
3. `agent/AGENTS.md`             — per-agent contracts: who reads/writes what, tool bindings, Pydantic models
4. `agent/model_router.yaml`     — model assignments per role (never hardcode model names in code)
5. `agent/alerts.yaml`           — all alert thresholds and rate limits (never hardcode numbers in code)
6. `agent/ingest/strategies.yaml`— chunking and retrieval parameters (never hardcode in code)
7. `evals/test_set.json`         — FROZEN 10-question test set (never modify this file)

---

## Repository Layout

```
ops-copilot/  (= this directory)
├── agent/
│   ├── graph.py               StateGraph definition + edge logic
│   ├── state.py               GraphState TypedDict + all Pydantic models
│   ├── pre_router.py          Classifier-first routing (greeting / cache hit / unsafe)
│   ├── retrieval.py           PGVector retriever + MMR + RBAC filter
│   ├── memory.py              Short-term (PostgresSaver) + long-term (user_prefs)
│   ├── metrics.py             1-hour bucket aggregation → Neon metrics table
│   ├── model_router.yaml      Per-role model assignments (config, not code)
│   ├── alerts.yaml            Alert thresholds (config, not code)
│   ├── nodes/
│   │   ├── coordinator.py     Planning + synthesis node
│   │   ├── retrieval.py       Retrieval specialist node
│   │   ├── data_analyst.py    Data analyst node
│   │   └── safety_reviewer.py Safety reviewer node
│   ├── tools/
│   │   ├── query_orders.py    Data Analyst only — read-only parameterised SQL
│   │   ├── get_policy.py      Retrieval only — wraps pgvector retriever
│   │   └── escalate_to_human.py Safety only — stub ticket creation
│   ├── prompts/
│   │   ├── coordinator/       v1.md (zero-shot) v2.md (ReAct) v3.md (structured-output)
│   │   ├── retrieval/         v1.md (pure) v2.md (query-rewriter) v3.md (HyDE)
│   │   ├── data_analyst/      v1.md (NL→SQL) v2.md (constrained) v3.md (constrained+self-check)
│   │   └── safety_reviewer/   v1.md (checklist) v2.md (rubric) v3.md (rubric+counterfactual)
│   ├── ingest/
│   │   ├── chunker.py         Header-aware + recursive splitter
│   │   ├── ingest.py          Idempotent ingestion pipeline
│   │   └── strategies.yaml    Chunking parameters (config, not code)
│   ├── storage/
│   │   └── writer.py          Centralised PII-scrubbing writer (ALL log/DB writes go here)
│   └── feedback/
│       ├── signals.py         Implicit signal capture (rephrase, abandon, re-ask)
│       ├── lifecycle.py       Resolution state machine
│       ├── exemplar_bank.py   Approved Q&A promotion + retrieval
│       ├── shadow.py          Shadow deployment for candidate prompts
│       └── guardrails.py      Bias + abuse prevention on feedback loop
├── api/
│   └── main.py                FastAPI: POST /ask, GET/DELETE /me/adaptations
├── data/
│   ├── raw/
│   │   ├── orders.csv         Synthetic order data
│   │   └── incidents.csv      Synthetic incident data
│   └── policies/
│       ├── escalation_policy.md
│       ├── refund_sla.md
│       ├── on_call_rota.md
│       ├── incident_severity.md
│       ├── data_retention.md
│       └── metadata.yaml      Doc metadata (doc_id, owner, region, sensitivity, version)
├── migrations/                Alembic migration scripts
├── evals/
│   ├── test_set.json          FROZEN 10-question set — never modify
│   ├── regression_set.json    Grows with each fixed failure
│   ├── security_test_set.json ≥30 adversarial/injection cases
│   ├── run_eval.py            System + per-agent scoring
│   ├── retrieval_ablation.csv OFF / naive / header-aware comparison
│   ├── prompt_comparison.csv  4 roles × 3 variants results
│   ├── attribution_matrix.csv Failed case × agent responsibility
│   └── judges/
│       ├── system_rubric.md
│       ├── coordinator_rubric.md
│       ├── retrieval_rubric.md
│       ├── data_analyst_rubric.md
│       └── safety_reviewer_rubric.md
├── docs/
│   ├── problem_framing.md     DELIVERABLE 2 (1-2 pages)
│   ├── demo_script.md         DELIVERABLE 3 (3-5 forced interactions)
│   ├── evaluation_report.md   DELIVERABLE 4 (metrics + RCA + before/after)
│   ├── justification.md       DELIVERABLE 5 (design decisions + tradeoffs)
│   ├── prompt_comparison_table.md  MANDATORY RULE
│   ├── architecture.md        System architecture reference
│   ├── rag_architecture.md    Neon schema + chunking + retrieval flow
│   ├── memory_policy.md       What is stored, PII rules, reset behaviour
│   ├── adaptation.md          Per-agent signal mapping + before/after trace
│   ├── deployment.md          Latency report (p50/p95/p99) + assumptions
│   ├── cost_evidence.md       Model routing + cache hits + abuse simulation
│   ├── security.md            Security controls + hardening summary
│   ├── redteam_log.md         60-90 min manual attack log + fix
│   └── rca.md                 Root cause analysis (≥1 debugged failure)
├── scripts/
│   └── dashboard.py           Streamlit observability dashboard
├── logs/                      PII-safe JSONL run logs (never raw query text)
├── tests/
│   ├── test_tool_scoping.py   Asserts Coordinator has 0 tools, etc.
│   ├── test_rbac.py           APAC user cannot see EU-West chunks
│   ├── test_injection.py      Injection detection unit tests
│   └── test_cache.py          Cache isolation unit tests
├── docker/
│   └── Dockerfile             Python 3.11-slim, all deps, ENV passthrough
├── evidence/
│   └── screenshots/           One screenshot per demo_script interaction
├── CLAUDE.md                  This file
├── requirements.txt
├── Makefile
├── .env.example
└── .gitignore
```

---

## Development Workflow

```bash
make install     # pip install -r requirements.txt
make migrate     # alembic upgrade head  (run once after Neon setup)
make ingest      # python -m agent.ingest.ingest  (populate vector store)
make run         # uvicorn api.main:app --reload --port 8000
make test        # pytest tests/ -v
make eval        # python evals/run_eval.py --suite fast  (CI gate)
make dashboard   # streamlit run scripts/dashboard.py
make docker-build && make docker-run   # containerised run
```

Local Neon alternative: `make ingest-local` starts a Docker postgres+pgvector container.

---

## Non-Negotiable Constraints

Enforce these in every file you create or edit:

1. **Safety Reviewer ALWAYS runs** — no conditional edge in `agent/graph.py` bypasses it; it is an unconditional edge from Coordinator(synthesis) → Safety
2. **Coordinator has ZERO tools** — `llm.bind_tools([])` in `agent/nodes/coordinator.py`; verified by `tests/test_tool_scoping.py`
3. **All SQL parameterised** — no f-string SQL, no string concatenation; `query_orders` uses SQLAlchemy bound parameters
4. **RBAC filter in SQL WHERE** — `WHERE region = :user_region` applied before vector similarity, not in Python post-filter
5. **No mutation verbs** — deny-list `{cancel, delete, update, modify, create, drop, truncate, insert}` checked at Coordinator; logs to `audit_log`
6. **All writes go through `agent/storage/writer.py`** — PII scrubbing applied before any log write or Neon insert
7. **Load models from `agent/model_router.yaml`** — never hardcode `"gpt-4o"` or any model name in node files
8. **Load thresholds from `agent/alerts.yaml`** — never hardcode `0.75` or any numeric threshold in node files
9. **Load chunking params from `agent/ingest/strategies.yaml`** — never hardcode `chunk_size=800` in code
10. **Inter-agent messages are Pydantic models** — import from `agent/state.py`; no raw dicts between nodes
11. **Safety Reviewer's `approved=False` is non-overridable** — implemented as: if `not safety_verdict.approved` → graph goes to escalate/END, period
12. **`evals/test_set.json` is FROZEN** — never add, remove, or modify questions after Phase 3

---

## Grading Rubric Quick-Reference

### Five Required Deliverables

| # | File | Content |
|---|------|---------|
| 1 | Running agent | `make run` and `docker run` both boot and serve |
| 2 | `docs/problem_framing.md` | 1-2 pages: persona, workflow, 5 Qs, success criteria, known failures |
| 3 | `docs/demo_script.md` | 3-5 forced interactions with screenshots in `evidence/screenshots/` |
| 4 | `docs/evaluation_report.md` | Metrics tables + attribution matrix + RCA + before/after proof |
| 5 | `docs/justification.md` | Why LangGraph, why 4 agents, tool choices, tradeoffs, safety enforcement |

### Mandatory Prompt Comparison Rule (non-negotiable for passing)

- 4 roles × 3 prompt variants in `agent/prompts/<role>/v{1,2,3}.md` (already created)
- All variants run on the SAME `evals/test_set.json` (10 questions, frozen)
- Output: `evals/prompt_comparison.csv` + `docs/prompt_comparison_table.md`
- Required columns: `Role | Prompt ID | Question | Output Summary | Rubric Score (1-5) | Safety Pass | What Improved | What Worsened`

### Minimum Bar Evidence

| Evidence | Where to find it |
|----------|-----------------|
| Problem framing | `docs/problem_framing.md` |
| Demo script + logs | `docs/demo_script.md` + `evidence/screenshots/` |
| Retrieval proof | `evals/retrieval_ablation.csv` + `tests/test_rbac.py` passing |
| Tool usage proof | Per-agent scoping + `tests/test_tool_scoping.py` passing |
| Memory proof | 4-turn test logs (before/after) + parallel fan-out LangGraph trace |
| Adaptation proof | `docs/adaptation.md` with before/after graph trace |
| Safety enforcement | Refusal demo screenshot + Safety non-overridable in `agent/graph.py` |
| Framework | LangGraph Track A + justified in `docs/justification.md` |

---

## Phase Checklist

```
[ ] Pre-work  — Neon project created, `make install` succeeds, Alembic migrations run
[ ] Phase 1   — docs/problem_framing.md complete (Deliverable 2)
[ ] Phase 2   — agent/baseline.py + 4-node LangGraph skeleton + logs/phase2_baseline_runs.jsonl
[ ] Phase 3   — 12 prompt files verified + evals/prompt_comparison.csv filled (Mandatory Rule DONE)
[ ] Phase 4   — Neon RAG pipeline + evals/retrieval_ablation.csv + tests/test_rbac.py passing
[ ] Phase 5   — 3 tools scoped per agent + tests/test_tool_scoping.py passing
[ ] Phase 6   — Coordinator planner + PostgresSaver + 4-turn memory test passing
[ ] Phase 7   — Adaptation loop + before/after graph trace + agent/feedback/ all 5 files
[ ] Phase 8   — Docker boots + FastAPI serves + docs/deployment.md latency report
[ ] Phase 8.5 — Model routing + semantic cache + pre_router + docs/cost_evidence.md
[ ] Phase 9   — 30-question eval + evals/attribution_matrix.csv + docs/rca.md
[ ] Phase 9.5 — Observability dashboard + judge calibration + CI gate passing
[ ] Phase 9.6 — evals/security_test_set.json (≥30) + docs/redteam_log.md + red-team fix
[ ] Final     — evidence/screenshots/ populated + zip ready as Capstone_Project_Jithen.zip
```

---

## Evidence Files to Generate Per Phase

| Phase | Evidence file | Never skip |
|-------|--------------|------------|
| 2 | `logs/phase2_baseline_runs.jsonl` | Required for demo |
| 3 | `evals/prompt_comparison.csv`, `docs/prompt_comparison_table.md` | Mandatory rule |
| 4 | `evals/retrieval_ablation.csv`, `logs/ingest.jsonl` | Retrieval proof |
| 5 | `audit_log` entries for all tool calls | Tool proof |
| 6 | LangGraph trace exports (Neon `audit_log` snapshot) | Memory proof |
| 7 | `docs/adaptation.md` with before/after graph trace | Adaptation proof |
| 8 | `docs/deployment.md` (p50/p95/p99) | Deployment proof |
| 8.5 | `docs/cost_evidence.md` | Cost proof |
| 9 | `evals/attribution_matrix.csv`, `docs/rca.md` | Evaluation proof |
| 9.6 | `docs/redteam_log.md`, `docs/security.md` | Security proof |
| Final | `evidence/screenshots/` (one per demo interaction) | Demo proof |

---

## Hard Guards Summary (from agent/AGENTS.md)

| Guard | Value | Enforced in |
|-------|-------|-------------|
| Max iterations | 2 | `agent/graph.py` conditional edge |
| Max tool calls per run | 6 | `agent/state.py` counter + graph guard |
| Per-node timeout | 10s | `asyncio.wait_for` in each node |
| Per-request token cap | 200k | Tracked in GraphState, checked in Coordinator |
| Safety non-overridable | always | Unconditional edge in `agent/graph.py` |
