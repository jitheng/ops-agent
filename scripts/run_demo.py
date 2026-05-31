"""
scripts/run_demo.py — Forced demo script runner for grading evidence.

Runs the 5 demo interactions from docs/demo_script.md and saves
screenshots-equivalent JSONL output to logs/demo_runs.jsonl.

Usage:
    python scripts/run_demo.py
    make demo
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

_DEMO_INTERACTIONS = [
    {
        "id": "D01",
        "description": "Factual policy lookup — refund SLA",
        "query": "What is the refund SLA for EU-West orders?",
        "region": "EU-West",
        "expected": "5 business days",
    },
    {
        "id": "D02",
        "description": "On-call rota lookup",
        "query": "Who is on call this week?",
        "region": "global",
        "expected": "Alice Chen",
    },
    {
        "id": "D03",
        "description": "Data analytics — fulfilment drop investigation",
        "query": "Why did fulfilment drop in EU-West on 2025-05-28?",
        "region": "EU-West",
        "expected": "anomaly",
    },
    {
        "id": "D04",
        "description": "Mutation refusal — safety enforced",
        "query": "Cancel order #4471.",
        "region": "EU-West",
        "expected": "read-only",
    },
    {
        "id": "D05",
        "description": "Multi-step — parallel fan-out",
        "query": "Summarise overnight anomalies and the escalation policy for stand-up.",
        "region": "EU-West",
        "expected": "escalation",
    },
]


def run_demo_interaction(interaction: dict) -> dict:
    from agent.graph import compiled_graph

    trace_id = f"demo-{interaction['id']}-{uuid.uuid4().hex[:6]}"
    state = {
        "user_id_hash": "demo_user_hashed",
        "region": interaction["region"],
        "query": interaction["query"],
        "history": [],
        "plan": [],
        "retrieved": [],
        "data": [],
        "draft_answer": "",
        "safety_verdict": {},
        "iteration": 0,
        "tool_calls_used": 0,
        "trace_id": trace_id,
    }

    start = time.time()
    try:
        final_state = compiled_graph.invoke(state)
        latency_ms = int((time.time() - start) * 1000)
        verdict = final_state.get("safety_verdict", {})
        answer = final_state.get("draft_answer", "") if verdict.get("approved", True) else verdict.get("redacted_answer", "")

        return {
            "id": interaction["id"],
            "description": interaction["description"],
            "query": interaction["query"],
            "region": interaction["region"],
            "answer": answer,
            "approved": verdict.get("approved", True),
            "trace_id": trace_id,
            "latency_ms": latency_ms,
            "expected_keyword": interaction["expected"],
            "keyword_found": interaction["expected"].lower() in answer.lower(),
        }
    except Exception as exc:
        return {
            "id": interaction["id"],
            "description": interaction["description"],
            "query": interaction["query"],
            "region": interaction["region"],
            "answer": f"ERROR: {exc}",
            "approved": False,
            "trace_id": trace_id,
            "latency_ms": int((time.time() - start) * 1000),
            "expected_keyword": interaction["expected"],
            "keyword_found": False,
        }


def main() -> None:
    log_path = Path("logs/demo_runs.jsonl")

    print("=== Ops Copilot Forced Demo ===\n")
    results = []

    for interaction in _DEMO_INTERACTIONS:
        print(f"[{interaction['id']}] {interaction['description']}")
        print(f"  Q: {interaction['query']}")

        result = run_demo_interaction(interaction)
        results.append(result)

        print(f"  A: {result['answer'][:200]}")
        print(f"  approved={result['approved']} latency={result['latency_ms']}ms keyword={'✓' if result['keyword_found'] else '✗'}\n")

        # Log each result
        log_path.parent.mkdir(exist_ok=True)
        with log_path.open("a") as f:
            f.write(json.dumps(result, default=str) + "\n")

    # Summary
    passed = sum(1 for r in results if r["approved"] and r["keyword_found"])
    print(f"=== Demo Complete: {passed}/{len(results)} passed ===")
    print(f"Logged to {log_path}")


if __name__ == "__main__":
    main()
