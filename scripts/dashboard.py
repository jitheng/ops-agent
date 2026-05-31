"""
scripts/dashboard.py — Streamlit observability dashboard.

Reads from the Neon metrics table and logs/ directory.
Usage: streamlit run scripts/dashboard.py
"""

from __future__ import annotations

import os
import json
from pathlib import Path

import streamlit as st

st.set_page_config(page_title="Ops Copilot Dashboard", layout="wide")
st.title("Ops Copilot — Observability Dashboard")

# ---------------------------------------------------------------------------
# Recent runs from JSONL logs
# ---------------------------------------------------------------------------

st.header("Recent Runs")

log_dir = Path("logs")
jsonl_files = sorted(log_dir.glob("*.jsonl"), reverse=True)[:5]

if not jsonl_files:
    st.info("No log files found. Run `make demo` or `make eval` to generate data.")
else:
    for log_file in jsonl_files:
        st.subheader(log_file.name)
        try:
            lines = log_file.read_text().strip().split("\n")
            records = [json.loads(line) for line in lines if line.strip()]
            if records:
                import pandas as pd
                df = pd.DataFrame(records)
                st.dataframe(df.tail(20), use_container_width=True)
        except Exception as e:
            st.error(f"Error reading {log_file.name}: {e}")

# ---------------------------------------------------------------------------
# Metrics from Neon (if connected)
# ---------------------------------------------------------------------------

st.header("Live Metrics")

db_url = os.getenv("NEON_DATABASE_URL", "")
if not db_url:
    st.warning("NEON_DATABASE_URL not set — showing placeholder metrics.")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Requests", "—")
    col2.metric("Approval Rate", "—")
    col3.metric("Avg Latency (p50)", "—")
    col4.metric("Daily Cost", "—")
else:
    try:
        from sqlalchemy import create_engine, text
        engine = create_engine(db_url)
        with engine.connect() as conn:
            row = conn.execute(text("""
                SELECT
                    SUM(total_requests) AS total_requests,
                    SUM(refusal_count) AS refusal_count,
                    AVG(p50_latency_ms) AS avg_p50,
                    SUM(total_cost_usd) AS total_cost
                FROM metrics
                WHERE bucket_start >= NOW() - INTERVAL '24 hours'
            """)).fetchone()

        total = row.total_requests or 0
        refusals = row.refusal_count or 0
        approval_rate = f"{((total - refusals) / total * 100):.1f}%" if total > 0 else "—"

        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Total Requests (24h)", total)
        col2.metric("Approval Rate", approval_rate)
        col3.metric("Avg Latency p50", f"{int(row.avg_p50 or 0)}ms")
        col4.metric("Daily Cost (USD)", f"${float(row.total_cost or 0):.4f}")
    except Exception as e:
        st.error(f"Could not connect to Neon: {e}")

st.caption("Refreshes on reload. Data sourced from Neon metrics table and logs/.")
