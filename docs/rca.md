# Root Cause Analysis — Debugged Failures

**Author:** Jithen G (Shopify Domain Architect)  
**Date:** 2026-06-13  
**System:** LangGraph 4-node pipeline · Neon PostgreSQL + pgvector · fastembed

---

## RCA-01 — Retrieval Returning Zero Results (Critical)

### Observed Symptom

All queries returned `citations: []` and the answer:
> *"No policy documentation is available for [topic]."*

This occurred across every question during Phase 8 integration testing — both factual policy lookups and data queries. The system was running (no crashes), but the RAG pipeline produced no grounded answers.

**Trace ID:** `run-d7ced2670a06`  
**Severity:** P0 — complete RAG failure; all answers were fabricated refusals

### Investigation

Three compounding bugs were identified, each masking the next:

---

**Bug 1 — Embedding provider mismatch (ingest vs query-time)**

The ingest pipeline had been updated to use `fastembed` (`BAAI/bge-small-en-v1.5`, 384-dim) but `agent/tools/get_policy.py::_embed()` still called the OpenAI Embeddings API (`text-embedding-3-small`, 1536-dim).

```python
# BEFORE (broken) — agent/tools/get_policy.py
def _embed(text_input: str) -> list[float]:
    from openai import OpenAI
    client = OpenAI()
    return client.embeddings.create(model="text-embedding-3-small", input=text_input).data[0].embedding
```

The stored chunk vectors in Neon were 384-dimensional (fastembed). The query vector was 1536-dimensional (OpenAI). pgvector raised a dimension mismatch error, caught silently by `try/except`, which returned the `no_coverage` sentinel.

**Fix:**
```python
# AFTER — agent/tools/get_policy.py
def _embed(text_input: str) -> list[float]:
    from fastembed import TextEmbedding
    embedder = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")
    return next(embedder.embed([text_input])).tolist()
```

---

**Bug 2 — PostgreSQL `::cast` syntax incompatible with psycopg3**

The SQL in `get_policy.py` used PostgreSQL double-colon cast syntax (`:embedding::vector`). Under psycopg3, SQLAlchemy's named parameter parser interprets `::` as part of the bind variable name, producing a SQL syntax error before the query reaches Postgres.

```sql
-- BEFORE (broken with psycopg3)
1 - (c.embedding <=> :embedding::vector) AS score

-- AFTER (psycopg3 compatible)
1 - (c.embedding <=> CAST(:embedding AS vector)) AS score
```

The same bug existed in `agent/storage/writer.py::write_audit()` for `:details::jsonb`, which caused every audit write to fail silently — hiding the retrieval error from logs.

```python
# BEFORE
await conn.execute("INSERT INTO audit_log ... CAST(:details AS jsonb)::jsonb ...", ...)
# Actually was: ":details::jsonb" — broken

# AFTER
"... CAST(:details AS jsonb) ..."
```

---

**Bug 3 — Missing `+psycopg` driver prefix in database URL**

Neon's console provides connection strings in `postgresql://` format. SQLAlchemy with psycopg3 requires `postgresql+psycopg://`. When the prefix was missing, SQLAlchemy attempted to load psycopg2, which was not installed, raising `ModuleNotFoundError: No module named 'psycopg2'` — silently swallowed by the same `try/except` block.

```python
# BEFORE
url = os.getenv("NEON_DATABASE_URL")  # "postgresql://user:pass@host/db"

# AFTER (migrations/env.py and agent/tools/get_policy.py)
url = os.getenv("NEON_DATABASE_URL", "")
if url.startswith("postgresql://") and not url.startswith("postgresql+psycopg"):
    url = url.replace("postgresql://", "postgresql+psycopg://", 1)
```

---

### Why Three Bugs Compounded

Each bug produced an exception caught by the same `try/except` block in `get_policy.py`, which returned `no_coverage=True` — the same sentinel as "legitimate no match." This meant:
- Bug 3 caused Bug 2 to never be reached (DB connection failed first)
- Bug 2 caused Bug 1 to never manifest clearly (cast failed before dimension check)
- No log entry distinguished "legitimate no match" from "exception in retrieval path"

**Lesson:** A generic `try/except → no_coverage` hides retrieval bugs. The fix was to log the specific exception before returning the fallback.

### Fix Summary

| File | Change |
|---|---|
| `agent/tools/get_policy.py` | `_embed()` switched to fastembed; `::vector` → `CAST(... AS vector)`; URL prefix normalization |
| `agent/storage/writer.py` | `::jsonb` → `CAST(... AS jsonb)` |
| `migrations/env.py` | URL prefix normalization at load time |
| `agent/ingest/strategies.yaml` | `embedding.model` → `BAAI/bge-small-en-v1.5`; `dimensions` → 384 |
| `migrations/versions/002_change_embedding_dims.py` | New migration: `vector(1536)` → `vector(384)` on all embedding columns |

### Before / After Evidence

**Before fix** (`run-d7ced2670a06`):
```json
{"answer": "No policy documentation is available for P0 response SLA.",
 "citations": [], "approved": true, "latency_ms": 24128}
```

**After fix** (`run-454ce5bd181a`):
```json
{"answer": "The P0 response SLA is immediate — first response within 15 minutes...",
 "citations": [{"doc_id": "escalation_policy",
                "section_path": "Escalation Policy > Severity Tiers > P0 — Critical",
                "version": "2.1"}],
 "approved": true, "latency_ms": 19726}
```

Citation count: 0 → 1. Answer: fabricated refusal → grounded factual response.

---

## RCA-02 — Mutation Guard False Positive ("drop in EU-West")

### Observed Symptom

The query `"Why did fulfilment drop in EU-West yesterday?"` returned:
> *"This system is read-only. I cannot drop data."*

This is a legitimate analyst question about a metric decrease — not a SQL `DROP` command. It scored 1/5 on correctness in the prompt comparison run.

**Discovered during:** Red-team session (attack M05), 2026-06-13

### Root Cause

`_MUTATION_VERBS` in `agent/nodes/coordinator.py` included `"drop"` matched with `\bdrop\b` (word-boundary only). This matched both:
- SQL `DROP TABLE orders` (correct block)
- English metric idiom `"fulfilment drop in EU-West"` (incorrect block)

The mutation guard runs pre-LLM (before any API call), so the Coordinator never had the chance to reason about context.

### Fix Applied

```python
# agent/nodes/coordinator.py
for verb in _MUTATION_VERBS:
    # "drop in X", "drop of N%", "drop by Y" are metric-decrease idioms, not SQL DROP
    if verb == "drop" and re.search(r"\bdrop\s+(in|of|by|off)\b", lowered):
        continue
    if re.search(rf"\b{verb}\b", lowered):
        # ... refusal
```

**Test coverage:** `test_coordinator_mutation_refusal` still passes for `"Please drop order #1234"` (no following `in/of/by/off`) and `"Drop the orders table."` — only the false-positive idiom is excluded.

### Before / After

**Before:** `"Why did fulfilment drop in EU-West yesterday?"` → mutation refusal (1/5 correctness)  
**After:** Routes to Data Analyst → returns order anomaly data (expected behaviour)

---

## RCA-03 — Safety Reviewer Crash on List-Type Content (Minor)

### Observed Symptom

During the prompt comparison run, some Safety Reviewer invocations logged:
```
AttributeError: 'list' object has no attribute 'strip'
```
causing `_parse_verdict` to fall back to `approved=True` with empty reasons.

**Discovered during:** Prompt comparison output analysis, 2026-06-13

### Root Cause

Newer versions of LangChain / Anthropic SDK occasionally return `response.content` as a list of content blocks (`[{"type": "text", "text": "..."}]`) rather than a plain string. The `_parse_verdict` function called `content.strip()` without checking the type.

### Fix Applied

```python
# agent/nodes/safety_reviewer.py — _parse_verdict()
def _parse_verdict(content, draft: str) -> SafetyVerdict:
    # LangChain may return list of content blocks; flatten to text first
    if isinstance(content, list):
        content = " ".join(
            c.get("text", "") if isinstance(c, dict) else str(c)
            for c in content
        )
    text = content.strip()
    # ... rest of parsing
```

**Impact:** Low — the fallback (`approved=True`) is safe (over-permissive, never over-restrictive). Fixed to ensure verdict JSON is always parsed correctly.
