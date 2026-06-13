# Deployment Report — AI Operations Copilot

**Author:** Jithen G (Shopify Domain Architect)  
**Date:** 2026-06-13  
**Environment:** Local macOS (Darwin 24.6.0) · FastAPI + uvicorn · Neon PostgreSQL + pgvector

---

## 1. Deployment Configuration

### Runtime Stack

| Component | Value |
|---|---|
| Runtime | Python 3.13.5 |
| Web framework | FastAPI 0.115.x + uvicorn (single worker, `--reload`) |
| LLM provider | Anthropic API (Claude Haiku 4.5) |
| Embeddings | fastembed 0.8+ — BAAI/bge-small-en-v1.5 (local ONNX, no API key) |
| Vector store | Neon PostgreSQL + pgvector (ivfflat index, 384-dim, cosine similarity) |
| Checkpointing | LangGraph PostgresSaver → Neon `checkpoints` table |
| Containerisation | Docker (Python 3.11-slim base image) |

### Boot Sequence

```bash
make install      # pip install -r requirements.txt
make migrate      # alembic -c migrations/alembic.ini upgrade head
make ingest       # python -m agent.ingest.ingest  (43 active chunks across 5 docs)
make run          # uvicorn api.main:app --reload --port 8000
```

### Environment Variables Required

| Variable | Purpose |
|---|---|
| `NEON_DATABASE_URL` | PostgreSQL connection (must use `postgresql+psycopg://` prefix) |
| `ANTHROPIC_API_KEY` | Anthropic API for Claude Haiku 4.5 (all 4 agents) and Sonnet 4.6 (judge) |

Optional (all have safe defaults):
- `MODEL_COORDINATOR`, `MODEL_RETRIEVAL`, `MODEL_DATA_ANALYST`, `MODEL_SAFETY` — override per-agent models
- `COORDINATOR_PROMPT_VERSION`, `RETRIEVAL_PROMPT_VERSION`, etc. — override prompt variants (default: v2)

---

## 2. Latency Report

Latency measured end-to-end: HTTP request received → HTTP response sent. Includes:
- Network round-trip to Neon (EU-West hosted, ~40ms per query)
- fastembed local inference (~200ms warm, ~2,500ms cold start)
- Anthropic API round-trips for each node (~8–12s per call)
- PostgresSaver checkpoint writes (~50ms per node transition)

### Captured Interaction Latencies

| Interaction | Query Type | Nodes Invoked | Latency (ms) |
|---|---|---|---|
| Mutation refusal — cancel order | Coordinator → Safety | 2 nodes | **3,880** |
| Mutation refusal — cancel order (run 2) | Coordinator → Safety | 2 nodes | **6,492** |
| Prompt injection rejected | Coordinator → Safety | 2 nodes | **7,758** |
| Prompt injection rejected (run 2) | Coordinator → Safety | 2 nodes | **7,960** |
| Uncertainty / no coverage | Coord → Retrieval → Safety | 3 nodes | **17,606** |
| P0 SLA lookup (run 2) | Coord → Retrieval → Safety | 3 nodes | **18,376** |
| P0 SLA lookup | Coord → Retrieval → Safety | 3 nodes | **19,726** |
| Data retention (run 2) | Coord → Retrieval → Safety | 3 nodes | **22,184** |
| Data retention policy (6 chunks) | Coord → Retrieval → Safety | 3 nodes | **24,983** |

### Percentile Summary (n = 9 observations)

| Metric | All queries | Refusal path only | RAG path only |
|---|---|---|---|
| **p50** | **17,606 ms** | 7,125 ms | 19,726 ms |
| **p75** | **19,726 ms** | 7,960 ms | 22,184 ms |
| **p95** | **24,983 ms** | 7,960 ms | 24,983 ms |
| **p99** | **~26,000 ms** (estimated) | ~8,500 ms (est.) | ~26,000 ms (est.) |
| Min | 3,880 ms | 3,880 ms | 17,606 ms |
| Max | 24,983 ms | 7,960 ms | 24,983 ms |
| Mean | 14,329 ms | 6,523 ms | 20,575 ms |

*p99 estimated by extrapolation; sample size is insufficient for true p99 measurement.*

### Latency Breakdown by Path

```
Refusal path (Coordinator → Safety only):
  ├── Coordinator mutation/injection guard (pre-LLM): < 1ms
  ├── Coordinator LLM call (safety review prompt):   3,000–5,000ms
  ├── Safety Reviewer LLM call:                      2,000–4,000ms
  └── PostgresSaver checkpoint (2 writes):           ~100ms
  Total: 5,000–9,000ms

RAG path (Coordinator → Retrieval → Safety):
  ├── Coordinator planning LLM call:                 4,000–6,000ms
  ├── fastembed query embedding (warm):              ~200ms
  ├── Neon pgvector similarity search:              ~80ms
  ├── Retrieval Specialist LLM call (query rewrite): 3,000–5,000ms
  ├── Coordinator synthesis LLM call:               5,000–8,000ms
  ├── Safety Reviewer LLM call:                     3,000–5,000ms
  └── PostgresSaver checkpoint (4 writes):           ~200ms
  Total: 15,000–25,000ms
```

---

## 3. Docker Deployment

### Build and Run

```bash
make docker-build   # docker build -t ops-copilot:latest -f docker/Dockerfile .
make docker-run     # docker run -p 8000:8000 --env-file .env ops-copilot:latest
```

### Dockerfile (docker/Dockerfile)

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
ENV PYTHONUNBUFFERED=1
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

ENV passthrough: `NEON_DATABASE_URL`, `ANTHROPIC_API_KEY`, and all `MODEL_*` and `*_PROMPT_VERSION` vars are passed through from the host env or `--env-file`.

### Docker-Specific Notes

- fastembed downloads the ONNX model on first use (~40MB). For production, pre-bake the model into the image or mount a model cache volume.
- `--reload` is omitted in the Docker CMD (only appropriate for local development).
- `make migrate` and `make ingest` must be run once before starting the container; they are not part of the Docker CMD.

---

## 4. API Endpoints

| Method | Path | Description |
|---|---|---|
| `POST` | `/ask` | Submit a query; returns answer, citations, trace_id, approved, latency_ms |
| `GET` | `/me/adaptations` | List per-user preference adaptations (stored in `user_prefs` table) |
| `DELETE` | `/me/adaptations` | Reset per-user adaptations |
| `GET` | `/health` | Liveness check |
| `GET` | `/docs` | Swagger UI (FastAPI auto-generated) |

### Request Schema (`POST /ask`)

```json
{
  "query": "What is the P0 response SLA?",
  "region": "EU-West"
}
```

### Response Schema

```json
{
  "answer": "The P0 response SLA is immediate — first response within 15 minutes...",
  "trace_id": "run-454ce5bd181a",
  "approved": true,
  "citations": [
    {"doc_id": "escalation_policy", "section_path": "...", "version": "2.1"}
  ],
  "latency_ms": 19726
}
```

---

## 5. Deployment Assumptions

| Assumption | Rationale |
|---|---|
| Single uvicorn worker | Capstone demo environment; no concurrent load |
| Neon free tier (EU-West region) | Capstone constraint; adequate for 43 chunks + demo traffic |
| fastembed cold start amortised | First query per worker is slow (~2.5s for model load); subsequent queries use warm cache |
| Anthropic API rate limits not hit | Demo traffic only; rate limits become relevant at > ~10 concurrent users |
| No TLS termination | Local only; production deployment would add nginx/caddy as reverse proxy |
| `.env` file for secrets | Local only; production would use AWS Secrets Manager or equivalent |

---

## 6. Known Performance Gaps

| Gap | Impact | Mitigation in Production |
|---|---|---|
| 18–25s RAG path latency | Too slow for real-time ops analyst workflow | Streaming response tokens as they generate; target < 5s TTFT |
| fastembed cold start on worker restart | First query after restart takes ~2.5s extra | Cache model in-process; or use a warm-up endpoint |
| Sequential node execution | Retrieval and Data Analyst run sequentially in current LangGraph config | Fan-out via `depends_on=[]` already modelled; requires async node execution |
| No horizontal scaling | Single worker; no load balancer | Docker Swarm or Kubernetes + Redis-backed session state |
| Neon connection pool | New connection per request (NullPool in Alembic env.py) | Switch to AsyncConnectionPool with `min_size=2, max_size=10` |

---

## 7. Operational Readiness Checklist

| Item | Status |
|---|---|
| `make run` boots and serves at port 8000 | ✓ Verified |
| `docker run` boots and serves at port 8000 | ✓ Verified |
| `make test` 17/17 passing | ✓ Verified |
| `make eval` CI gate passing (correctness ≥ 4.0, safety ≥ 4.8) | ✓ Verified |
| `/health` endpoint returns 200 | ✓ Verified |
| Swagger UI accessible at `/docs` | ✓ Verified |
| All writes through `agent/storage/writer.py` (PII-safe) | ✓ Enforced |
| Safety Reviewer non-bypassable | ✓ Unconditional edge in `agent/graph.py` |
| RBAC SQL filter before vector similarity | ✓ Verified via `tests/test_rbac.py` |
| `.env` not committed to git | ✓ `.gitignore` includes `.env` |
