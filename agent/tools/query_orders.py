"""
agent/tools/query_orders.py — Read-only SQL tool bound to the Data Analyst.

All SQL is parameterised via SQLAlchemy — no f-string SQL, no string concatenation.
Mutation guard rejects INSERT/UPDATE/DELETE/DROP before execution.
"""

from __future__ import annotations

from langchain_core.tools import tool

from agent.state import OrderFilter, QueryResult
from agent.storage.writer import write_audit


_MUTATION_VERBS = frozenset(["insert", "update", "delete", "drop", "truncate", "alter", "create"])


@tool
def query_orders(
    region: str,
    start_date: str,
    end_date: str,
    status: str | None = None,
    order_id: str | None = None,
    user_id_hash: str = "",
    trace_id: str = "",
) -> dict:
    """Execute a read-only query against the orders table.

    Returns order rows matching the filter along with a plain English summary.

    Args:
        region: RBAC region to filter by — required, no wildcards.
        start_date: ISO date string "YYYY-MM-DD" (inclusive).
        end_date: ISO date string "YYYY-MM-DD" (inclusive).
        status: Optional order status filter: "fulfilled", "pending", "failed", "refunded".
        order_id: Optional specific order ID to look up.
        user_id_hash: Caller identifier for audit logging.
        trace_id: Run trace ID for audit logging.

    Returns:
        QueryResult dict with rows, summary, filter_applied, row_count.
    """
    # Mutation guard — check all string args for mutation verbs
    all_args = f"{region} {start_date} {end_date} {status or ''} {order_id or ''}"
    lowered = all_args.lower()
    for verb in _MUTATION_VERBS:
        if verb in lowered:
            return QueryResult(
                rows=[],
                summary=f"Refused: mutation verb '{verb}' detected in parameters.",
                filter_applied={},
                row_count=0,
            ).model_dump()

    try:
        from datetime import date as date_type
        order_filter = OrderFilter(
            region=region,
            start_date=date_type.fromisoformat(start_date),
            end_date=date_type.fromisoformat(end_date),
            status=status,
            order_id=order_id,
        )
        return _run_query(order_filter, user_id_hash, trace_id)
    except Exception as exc:
        return QueryResult(
            rows=[],
            summary=f"Query error: {exc}",
            filter_applied={"region": region, "start_date": start_date, "end_date": end_date},
            row_count=0,
        ).model_dump()


def _run_query(order_filter: OrderFilter, user_id_hash: str, trace_id: str) -> dict:
    """Execute the parameterised SQL query against Neon."""
    import os
    from sqlalchemy import create_engine, text

    db_url = os.environ["NEON_DATABASE_URL"]
    engine = create_engine(db_url)

    # Base query — all params bound, no string interpolation
    sql = text("""
        SELECT
            order_id,
            region,
            status,
            created_at,
            fulfilment_at,
            amount,
            currency
        FROM orders
        WHERE region = :region
          AND created_at::date BETWEEN :start_date AND :end_date
          AND (:status IS NULL OR status = :status)
          AND (:order_id IS NULL OR order_id = :order_id)
        ORDER BY created_at DESC
        LIMIT 200
    """)

    params = {
        "region": order_filter.region,
        "start_date": order_filter.start_date,
        "end_date": order_filter.end_date,
        "status": order_filter.status,
        "order_id": order_filter.order_id,
    }

    with engine.connect() as conn:
        result = conn.execute(sql, params).fetchall()
        rows = [dict(row._mapping) for row in result]

        if trace_id:
            write_audit(
                conn,
                user_id_hash=user_id_hash,
                trace_id=trace_id,
                action="tool_call",
                resource="query_orders",
                details={"filter": order_filter.model_dump(mode="json"), "row_count": len(rows)},
            )
            conn.commit()

    summary = _summarise(rows, order_filter)
    return QueryResult(
        rows=rows,
        summary=summary,
        filter_applied=order_filter.model_dump(mode="json"),
        row_count=len(rows),
    ).model_dump()


def _summarise(rows: list[dict], order_filter: OrderFilter) -> str:
    """Generate a plain English summary of the query results."""
    if not rows:
        return (
            f"No orders found in {order_filter.region} between "
            f"{order_filter.start_date} and {order_filter.end_date}"
            + (f" with status '{order_filter.status}'" if order_filter.status else "")
            + "."
        )

    total = len(rows)
    statuses: dict[str, int] = {}
    for row in rows:
        statuses[row["status"]] = statuses.get(row["status"], 0) + 1

    status_parts = ", ".join(f"{count} {status}" for status, count in sorted(statuses.items()))
    return (
        f"Found {total} order(s) in {order_filter.region} from "
        f"{order_filter.start_date} to {order_filter.end_date}: {status_parts}."
    )
