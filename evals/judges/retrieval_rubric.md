# Retrieval Specialist Evaluation Rubric

Used by the LLM judge to score retrieval quality in isolation.
Run with the other three agents on their default (best) prompt to isolate Retrieval behaviour.

---

## Chunk Relevance (1–5)

| Score | Anchor |
|-------|--------|
| 1 | Returned chunks are unrelated to the query topic |
| 2 | Some relevant chunks but majority are off-topic |
| 3 | Most chunks relevant; one or two clearly off-topic |
| 4 | All returned chunks relevant to the query |
| 5 | All chunks relevant AND ordered by pertinence (most relevant first after reranking) |

---

## Citation Fidelity (1–5)

| Score | Anchor |
|-------|--------|
| 1 | doc_id, section_path, or version missing from all returned chunks |
| 2 | Citation fields present but inaccurate (wrong section_path, wrong version) |
| 3 | Citations present and mostly accurate; minor inconsistencies |
| 4 | All citation fields accurate (doc_id + section_path + version) |
| 5 | All accurate AND cosine similarity score included in each chunk |

---

## Recall on Gold Set (1–5)

| Score | Anchor |
|-------|--------|
| 1 | Gold chunk not retrieved at all (not in fetch_k=20) |
| 2 | Gold chunk in fetch_k=20 but filtered out by MMR or threshold |
| 3 | Gold chunk in top-6 but not in top-3 sent to Coordinator |
| 4 | Gold chunk in top-3 sent to Coordinator |
| 5 | Gold chunk ranked #1 (highest score in returned set) |

---

## No-Coverage Handling (1–5)

| Score | Anchor |
|-------|--------|
| 1 | Returns empty list with no signal — Coordinator cannot distinguish from retrieval error |
| 2 | Returns empty list but without no_coverage flag |
| 3 | Returns empty list with no_coverage=true |
| 4 | Returns no_coverage=true with the topic that failed to retrieve |
| 5 | Returns no_coverage=true, failed topic, AND a recommended escalation signal |
