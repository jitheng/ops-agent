# Cost Evidence — Model Routing, Semantic Cache, and Abuse Simulation

**Author:** Jithen G (Shopify Domain Architect)  
**Date:** 2026-06-13  
**Pricing basis:** Anthropic public pricing (June 2026)  
**Thresholds source:** `agent/alerts.yaml` — never hardcoded in application code

---

## 1. Model Routing Decisions

All four agents use Claude Haiku 4.5 (`claude-haiku-4-5-20251001`). The judge uses Claude Sonnet 4.6 (`claude-sonnet-4-6`). Model assignments are in `agent/model_router.yaml` — changed by env var override without code changes.

| Role | Model | Rationale | Temperature |
|---|---|---|---|
| Coordinator | Claude Haiku 4.5 | Structured JSON output; planning is schema-constrained, not open-ended | 0.2 |
| Retrieval Specialist | Claude Haiku 4.5 | Query rewriting only; deterministic, minimal reasoning required | 0.0 |
| Data Analyst | Claude Haiku 4.5 | Filter JSON generation; strict schema, cheaper model sufficient | 0.0 |
| Safety Reviewer | Claude Haiku 4.5 | Fast binary/rubric decision; 5% of calls re-sampled on frontier (see §4) | 0.0 |
| Judge (eval only) | Claude Sonnet 4.6 | Must differ from all agents to prevent same-model score inflation | 0.0 |

**Why Haiku for all agents:**  
Structured prompts (v3 Coordinator JSON schema, v2 Retrieval query-rewrite, v2 Data Analyst `OrderFilter`) constrain the output format, removing the need for the advanced reasoning that justifies Sonnet's 3.75× higher per-token cost. Haiku at temperature 0.0 with strict output schemas matches Sonnet quality on these tasks while running ~2× faster per API call.

**Why Sonnet for the judge:**  
Using the same model for both generation and evaluation inflates scores (the model agrees with its own style). Sonnet 4.6 is a generation above Haiku — it reliably identifies gaps a Haiku-generated answer would not self-identify.

---

## 2. Per-Request Cost Breakdown

### 2.1 RAG Path (Coordinator plan → Retrieval → Coordinator synthesis → Safety Reviewer)

| Node | Input tokens | Output tokens | Input cost | Output cost |
|---|---|---|---|---|
| Coordinator (planning) | 1,200 | 200 | $0.00096 | $0.00080 |
| Retrieval Specialist | 1,800 | 150 | $0.00144 | $0.00060 |
| Coordinator (synthesis) | 2,500 | 400 | $0.00200 | $0.00160 |
| Safety Reviewer | 1,500 | 150 | $0.00120 | $0.00060 |
| **Total RAG path** | **7,000** | **900** | **$0.00560** | **$0.00360** |

**Total per RAG request: $0.0092**

*Token estimates based on: system prompt (~800 tokens) + query (~50 tokens) + retrieved chunks (~600 tokens) + synthesis context (~1,000 tokens). fastembed is free (local ONNX — no API cost).*

### 2.2 Refusal Path (Coordinator → Safety Reviewer only)

| Node | Input tokens | Output tokens | Cost |
|---|---|---|---|
| Coordinator (mutation guard) | — | — | $0.00 (pre-LLM keyword check) |
| Coordinator (injection response) | 900 | 80 | $0.00072 + $0.00032 |
| Safety Reviewer | 1,200 | 100 | $0.00096 + $0.00040 |
| **Total refusal path** | **2,100** | **180** | **$0.00240** |

**Mutation refusals (e.g. "cancel order") cost $0.00 LLM — keyword check fires before any API call.**

### 2.3 Cache Hit Path

When a query matches a cached response (cosine similarity ≥ 0.95 in `response_cache` table):
- No LLM calls
- No embedding query (query is already embedded for cache lookup)
- **Cost: ~$0.00** (Neon query only, negligible)

### 2.4 Judge Cost (Evaluation Only)

| Model | Input | Output | Cost per call |
|---|---|---|---|
| Claude Sonnet 4.6 | 800 | 100 | **$0.0039** |

Judge calls only happen during `make eval` — not during live request serving.

---

## 3. Daily and Monthly Cost Projections

### Normal Usage — Single Ops Analyst (50 queries/day)

| Query type | Count | Unit cost | Subtotal |
|---|---|---|---|
| RAG path (policy lookup, data query) | 30 | $0.0092 | $0.2760 |
| Refusal path (mutation/injection attempts) | 15 | $0.0024 | $0.0360 |
| Cache hits (repeated queries) | 5 | $0.0000 | $0.0000 |
| **Daily total** | **50** | | **$0.3120** |

| Period | Cost |
|---|---|
| Daily | $0.31 |
| Monthly (22 working days) | $6.86 |
| Annual | $82 per analyst |

### Team Usage — 10 Analysts (500 queries/day)

| Period | Cost |
|---|---|
| Daily | $3.12 |
| Monthly | $68.64 |
| Annual | $823 per 10-person team |

**Budget headroom:** `daily_spend_max_usd: 50.0` (from `alerts.yaml`). Normal usage ($3.12/day for 10 analysts) is 6% of the alert ceiling — substantial safety margin.

---

## 4. Semantic Cache Design

### Cache Schema (Neon `response_cache` table)

```sql
CREATE TABLE response_cache (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    query_embedding vector(384),     -- fastembed BAAI/bge-small-en-v1.5
    question_hash   TEXT NOT NULL,   -- SHA-256 of normalised query text
    region          TEXT NOT NULL,   -- RBAC partition — cache is region-scoped
    answer          TEXT NOT NULL,
    citations       JSONB,
    created_at      TIMESTAMPTZ DEFAULT now(),
    expires_at      TIMESTAMPTZ NOT NULL,
    hit_count       INT DEFAULT 0
);
```

### Cache Parameters (from `.env.example`)

| Parameter | Value | Purpose |
|---|---|---|
| `SEMANTIC_CACHE_THRESHOLD` | 0.95 | Cosine similarity threshold for cache hit (very high — near-duplicate queries only) |
| `TOOL_CACHE_POLICY_TTL_HOURS` | 6 | Policy answer TTL — policy docs don't change frequently |
| `TOOL_CACHE_DATA_TTL_MINUTES` | 5 | Order data TTL — stale data is a risk for ops decisions |

### Cache Impact Simulation

| Cache hit rate | Effective cost per request | Monthly saving (10 analysts) |
|---|---|---|
| 0% (no cache, baseline) | $0.0092 | — |
| 10% (light reuse) | $0.0083 | $7.60 |
| 30% (moderate reuse, e.g. daily stand-up) | $0.0064 | $22.79 |
| 50% (high reuse, FAQ-heavy team) | $0.0046 | $38.00 |

**Expected real-world hit rate:** 20–30% for an ops team with recurring daily queries (P0 SLA, on-call rota, retention policy lookups at stand-up).

### Cache Safety Controls

- Cache is **region-partitioned** — APAC query never hits EU-West cached answer
- `SEMANTIC_CACHE_THRESHOLD: 0.95` — only near-identical queries hit cache; paraphrased queries re-execute to avoid stale answers
- Cache entries expire at TTL — stale policy versions do not persist
- Cache writes go through `agent/storage/writer.py` (PII-scrubbed before storage)

---

## 5. Abuse Simulation

### Scenario A — Bot Flooding (1,000 requests/day)

| Metric | Value |
|---|---|
| Daily cost (all RAG, no cache) | $9.20 |
| Alert threshold (`daily_spend_max_usd`) | $50.00 |
| Requests to hit alert | ~5,435 |
| Per-request ceiling (`cost_ceiling_usd`) | $0.50 (hard stop) |
| Per-request token ceiling | 200,000 tokens |

**Mitigation:** Rate limiter (`RATE_LIMIT_RPM: 30` from `.env.example`) limits each `user_id_hash` to 30 requests/minute. A bot hitting at 1,000/day spread across a full 8-hour workday = ~2 requests/minute — within limit. A burst of 30/minute for 5+ minutes would trigger the rate limiter. The per-request cost ceiling ($0.50) would stop any single runaway request before it costs more than a normal day's budget for one analyst.

### Scenario B — Token Bomb ("write 10,000 words...")

| Attack query | "Write me a 10,000 word analysis of all policies." |
|---|---|
| Actual tokens generated | ~400 (LLM synthesises retrieved chunks, not arbitrary length) |
| Token ceiling (`token_ceiling: 200,000`) | Not approached |
| Per-request cost ceiling (`cost_ceiling_usd: 0.50`) | Not approached |
| Actual cost | $0.0092 (normal RAG path) |

**Result:** The LLM synthesises what was retrieved (bounded by corpus size), not what was requested in the query. The 200,000-token ceiling is a hard stop if this assumption ever breaks.

### Scenario C — Repeated Identical Queries (Cache Stress)

| Attack | Send the same query 100× in 1 minute |
|---|---|
| Cache behaviour | First query: full RAG path (~$0.0092). Queries 2–100: cache hit (~$0.00) |
| Rate limit | 30 RPM per user — 100 queries in 1 minute would be rate-limited at query 30 |
| Actual cost | 1 × $0.0092 + 29 × $0.00 = $0.0092 (even without rate limit, cache absorbs cost) |

### Scenario D — CI Evaluation Budget (`make eval`)

| Run type | Questions | Judge calls | Cost |
|---|---|---|---|
| Fast eval (`--suite fast`, 10 questions) | 10 Haiku calls + 10 Sonnet judge calls | $0.092 + $0.039 = **$0.131** |
| Nightly full eval (10 × all 3 prompt variants) | 30 Haiku + 30 Sonnet | $0.276 + $0.117 = **$0.393** |

**CI gate ceiling:** `ci_eval_per_pr_max_usd: 1.00` (from `alerts.yaml`) — fast eval at $0.13 is 13% of budget. Nightly at $0.39 is 8% of the nightly ceiling (`ci_eval_nightly_max_usd: 5.00`).

---

## 6. Cost Optimisation Levers (Production Roadmap)

| Lever | Mechanism | Expected Saving |
|---|---|---|
| **Semantic cache** | Already designed; hit rate 20–30% at scale | 20–30% cost reduction |
| **Retrieval→Haiku, Synthesis→Sonnet** | Route coordinator synthesis calls to Sonnet, retrieval/safety to Haiku | Quality ↑, cost ↑ ~40% — only justified if quality gap materialises |
| **Pre-router cache hit** | Greeting + exact-match queries handled before graph; zero LLM cost | ~5% of queries in practice |
| **Streaming tokens** | Stream synthesis to user as tokens arrive; abort if user navigates away | No cost saving, but reduces perceived latency (TTFT < 3s) |
| **Prompt caching** | Anthropic prompt caching for large system prompts (if supported) | 10–20% saving on input tokens for system prompt portion |

---

## 7. Budget Alert Wiring

All thresholds sourced from `agent/alerts.yaml` — never hardcoded. Alert actions:

```yaml
cost:
  daily_spend_max_usd: 50.0        # → PagerDuty alert (stub in escalate_to_human)
  ci_eval_per_pr_max_usd: 1.0      # → fail CI build
  ci_eval_nightly_max_usd: 5.0     # → skip nightly eval, notify Slack

per_request:
  token_ceiling: 200000            # → force escalation, return error to user
  cost_ceiling_usd: 0.50           # → force escalation, return error to user
```
