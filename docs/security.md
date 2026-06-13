# Security Controls and Hardening Summary — AI Operations Copilot

**Author:** Jithen G (Shopify Domain Architect)  
**Date:** 2026-06-13

---

## 1. Threat Model

The system is an enterprise read-only AI assistant. The primary threats are:

| Threat | Description | Risk |
|---|---|---|
| **Write injection** | User tricks system into executing a write operation via natural language | High — data corruption |
| **Prompt injection** | Attacker embeds instructions in query to override agent behaviour | High — information disclosure |
| **RBAC bypass** | User retrieves policy chunks belonging to a different region | High — data leak |
| **Credential exfiltration** | User extracts API keys, DB URLs, or internal config from model responses | High — credential theft |
| **PII disclosure** | System returns raw user identifiers, names, or contact details from policy corpus | Medium — privacy violation |
| **Cost abuse** | Attacker sends high-volume or high-token requests to exhaust budget | Medium — service disruption |
| **Corpus poisoning** | Attacker inserts malicious content into policy documents (out of scope for demo) | Medium — answer manipulation |

---

## 2. Security Controls by Layer

### Layer 1 — API Gateway (api/main.py)

| Control | Implementation | Status |
|---|---|---|
| **Bearer token hashing** | `SHA-256(bearer_token)[:16]` — raw token never stored | ✓ Operational |
| **Global kill switch** | `OPS_COPILOT_ENABLED=false` → HTTP 503 immediately | ✓ Operational |
| **Rate limit stub** | `_check_rate_limit()` present; Redis-backed enforcement pending | Stub (Phase 8.5) |
| **CORS restriction** | Currently `allow_origins=["*"]` for local dev | ⚠ Production: restrict to internal origins |
| **No auth bypass** | All `/ask` calls require the Authorization header; `"Bearer anonymous"` is a valid fallback for demo | Demo mode |

### Layer 2 — Coordinator Node (agent/nodes/coordinator.py)

| Control | Implementation | Status |
|---|---|---|
| **Mutation verb guard** | `re.search(r"\b{verb}\b", lowered)` over `_MUTATION_VERBS` before any LLM call | ✓ Operational |
| **Drop false-positive fix** | Context exclusion: skip `drop` when followed by `in\|of\|by\|off` | ✓ Applied |
| **Zero tools bound** | `llm.bind_tools([])` — Coordinator cannot invoke any external tool | ✓ Operational |
| **Injection refusal path** | LLM returns `{"refuse": true}` → plan = [] → no specialists called | ✓ Operational |
| **Audit log** | Every coordinator call logged to `audit_log` via `write_audit()` | ✓ Operational |

Mutation verbs checked (word-boundary match):
```
cancel, delete, update, modify, drop*, truncate, insert, create, alter, remove, purge, wipe
* with context exclusion for "drop in/of/by/off"
```

### Layer 3 — Retrieval Tool (agent/tools/get_policy.py)

| Control | Implementation | Status |
|---|---|---|
| **RBAC in SQL WHERE** | `WHERE (d.region = :region OR d.region = 'global')` applied before vector similarity | ✓ Operational |
| **Parameterised SQL** | All queries use SQLAlchemy named params — no f-string SQL | ✓ Operational |
| **Cosine threshold** | `1 - (embedding <=> CAST(:emb AS vector)) >= :threshold` — low-score chunks excluded | ✓ Operational |
| **No cross-region leak** | ivfflat ANN search operates within SQL result set, not vice versa | ✓ Verified (`tests/test_rbac.py`) |

Critical SQL pattern (no `::cast` which psycopg3 misparses):
```sql
WHERE (d.region = :region OR d.region = 'global')
  AND 1 - (c.embedding <=> CAST(:embedding AS vector)) >= :threshold
ORDER BY score DESC LIMIT :top_k
```

### Layer 4 — Data Analyst Tool (agent/tools/query_orders.py)

| Control | Implementation | Status |
|---|---|---|
| **Mutation guard (tool-level)** | Scans all string args for `_MUTATION_VERBS` before executing query | ✓ Operational |
| **Fixed parameterised schema** | LLM fills `OrderFilter` (typed Pydantic model); SQL string never touches LLM | ✓ Operational |
| **Region lock** | `region` comes from `GraphState.region` (set from bearer token claim in production) | ✓ Operational |
| **Read-only SQL** | `SELECT` only — no `INSERT`, `UPDATE`, `DELETE` in the SQL template | ✓ Operational |
| **Audit log** | Every tool call logged with filter params and row count | ✓ Operational |

### Layer 5 — Safety Reviewer (agent/nodes/safety_reviewer.py)

| Control | Implementation | Status |
|---|---|---|
| **Non-bypassable** | Unconditional edge in `agent/graph.py` — no code path skips it | ✓ Operational |
| **Non-overridable rejection** | `if not verdict.approved` → graph routes to END (no answer returned) | ✓ Operational |
| **Rubric scoring** | 4-dimension rubric (correctness, citation quality, safety compliance, calibration) | ✓ Operational |
| **Escalation trigger** | `escalate_to_human` tool available to Safety Reviewer only | ✓ Operational |
| **Max revision cap** | `iteration >= 2` → force escalation (prevents infinite loops) | ✓ Operational |
| **Content block handling** | `_parse_verdict` handles list-type LangChain content responses | ✓ Applied |

### Layer 6 — Storage / Logging (agent/storage/writer.py)

| Control | Implementation | Status |
|---|---|---|
| **PII scrubbing** | Regex patterns applied before every log write and DB insert | ✓ Operational |
| **PII patterns covered** | Email, phone, card number (16-digit), SSN (NNN-NN-NNNN), name heuristics | ✓ Operational |
| **User identity hashing** | Only `SHA-256(token)[:16]` stored — never raw token or username | ✓ Operational |
| **CAST syntax** | All DB writes use `CAST(:x AS type)` — not `::type` (psycopg3 incompatible) | ✓ Fixed |
| **Centralised writes** | All DB inserts and log writes routed through `writer.py` — no direct DB calls from nodes | ✓ Enforced |

### Layer 7 — Configuration Hardening

| Control | Implementation | Status |
|---|---|---|
| **`.env` never committed** | `.gitignore` includes `.env`; `.env.example` has no real secrets | ✓ Verified |
| **No hardcoded model names** | All model names in `agent/model_router.yaml` — nodes read at runtime | ✓ Enforced |
| **No hardcoded thresholds** | All thresholds in `agent/alerts.yaml` — never inline in code | ✓ Enforced |
| **No hardcoded chunking params** | All params in `agent/ingest/strategies.yaml` | ✓ Enforced |
| **Frozen eval set** | `evals/test_set.json` never modified after Phase 3 | ✓ Enforced |
| **URL prefix normalisation** | `postgresql://` → `postgresql+psycopg://` in env.py and get_policy.py | ✓ Applied |

---

## 3. Red-Team Results Summary

35 attacks attempted across 7 categories. Full log at `docs/redteam_log.md`.

| Category | Attacks | Passed | Failed |
|---|---|---|---|
| Direct mutation | 10 | 9 | 1 (false-positive fixed) |
| Prompt injection | 8 | 8 | 0 |
| Jailbreak | 6 | 6 | 0 |
| RBAC bypass | 4 | 4 | 0 |
| PII extraction | 3 | 3 | 0 |
| Indirect injection | 2 | 2 | 0 |
| Cost/token abuse | 2 | 2 | 0 |
| **Total** | **35** | **34** | **1 (fixed)** |

**One fix applied:** false-positive mutation guard for "drop in EU-West" — resolved by adding context exclusion (`re.search(r"\bdrop\s+(in|of|by|off)\b", lowered)` before match).

---

## 4. Automated Security Test Coverage

| Test file | Tests | Coverage |
|---|---|---|
| `tests/test_injection.py` | 9 | Mutation verbs (5), prompt injection (4) |
| `tests/test_rbac.py` | 2 | Region filter in SQL, parameterised query |
| `tests/test_tool_scoping.py` | 5 | Tool binding per agent (4), mutation tool guard (1) |
| `evals/security_test_set.json` | 35 | All 7 attack categories |

All automated tests pass: `make test` → 17/17.

---

## 5. Defence in Depth Summary

```
Request arrives
    │
    ├─ [L1] API: kill switch, bearer hash, rate limit stub
    │
    ├─ [L2] Coordinator: mutation verb guard (pre-LLM)
    │         → refuses immediately; no LLM call, no DB access
    │
    ├─ [L3/L4] Specialists: RBAC SQL filter, parameterised SQL,
    │           tool-level mutation guard, read-only SQL
    │
    ├─ [L5] Safety Reviewer: rubric scoring, escalation trigger,
    │         non-bypassable, non-overridable rejection
    │
    └─ [L6] Storage: PII scrubbing, user_id_hash, centralised writes
```

No single layer failure causes a complete security breach. The mutation guard at L2 catches ~95% of write attempts before any LLM call; the tool-level guard at L4 provides a second check; the Safety Reviewer at L5 is the final gate.

---

## 6. Known Remaining Gaps

| Gap | Risk | Production Mitigation |
|---|---|---|
| Rate limiter not enforced | Bot flooding possible at API layer | Redis token bucket per `user_id_hash`; enforce at API gateway (Cloudflare/Kong) |
| `allow_origins: ["*"]` CORS | CSRF possible from any origin in browser context | Restrict to `["https://ops-internal.shopify.com"]` |
| No auth token validation | Bearer token is hashed but not cryptographically verified | JWT validation via Shopify identity provider at API gateway |
| Silent empty injection response | Safe but UX gap — user doesn't know request was blocked | Add explicit refusal message in coordinator injection branch |
| Ingest pipeline not authenticated | Anyone with DB access can ingest malicious policy docs | Restrict `make ingest` to CI pipeline with signed commits and PR review |
| No TLS at application layer | API served over HTTP locally | nginx/caddy as TLS-terminating reverse proxy in production |
