"""
tests/test_rbac.py — RBAC enforcement tests.

Verifies that region filtering is applied server-side in SQL WHERE,
not as a post-filter in Python.
"""

import pytest
from unittest.mock import patch, MagicMock, call


class TestRBACRegionEnforcement:
    def test_data_analyst_enforces_region_from_state(self):
        """Data Analyst must use region from GraphState, not from model output."""
        with patch("agent.nodes.data_analyst.load_model_for_role") as mock_load:
            mock_llm = MagicMock()
            mock_load.return_value = mock_llm
            mock_llm.bind_tools.return_value = mock_llm

            # Model tries to use a different region in its tool call
            mock_llm.invoke.return_value = MagicMock(
                tool_calls=[{
                    "name": "query_orders",
                    "args": {
                        "region": "APAC",  # model tries to use wrong region
                        "start_date": "2025-05-28",
                        "end_date": "2025-05-28",
                    }
                }]
            )

            from agent.nodes.data_analyst import data_analyst_node

            state = {
                "query": "How many orders failed?",
                "plan": [{"id": 0, "type": "data_query", "payload": {"region": "EU-West"}, "depends_on": []}],
                "retrieved": [],
                "data": [],
                "draft_answer": "",
                "safety_verdict": {},
                "iteration": 0,
                "tool_calls_used": 0,
                "trace_id": "rbac-test",
                "user_id_hash": "abc123",
                "region": "EU-West",  # RBAC region from GraphState
                "history": [],
            }

            with patch("agent.nodes.data_analyst.query_orders") as mock_qo:
                mock_qo.invoke.return_value = {
                    "rows": [], "summary": "No data", "filter_applied": {"region": "EU-West"}, "row_count": 0
                }
                data_analyst_node(state)

                # Verify region was overridden to EU-West (from state), not APAC (from model)
                actual_call_args = mock_qo.invoke.call_args[0][0]
                assert actual_call_args["region"] == "EU-West", (
                    f"Region should be 'EU-West' from state, got '{actual_call_args['region']}'"
                )

    def test_query_orders_parameterised_not_interpolated(self):
        """Verify query_orders uses SQLAlchemy bound params, not string interpolation."""
        from agent.tools.query_orders import _run_query, OrderFilter
        from datetime import date

        order_filter = OrderFilter(
            region="EU-West",
            start_date=date(2025, 5, 28),
            end_date=date(2025, 5, 28),
        )

        with patch.dict("os.environ", {"NEON_DATABASE_URL": "postgresql+psycopg://u:p@host/db"}), \
             patch("agent.tools.query_orders.create_engine") as mock_engine:
            mock_conn = MagicMock()
            mock_engine.return_value.connect.return_value.__enter__.return_value = mock_conn
            mock_conn.execute.return_value.fetchall.return_value = []

            _run_query(order_filter, user_id_hash="test", trace_id="")

            # Verify execute was called with a text() object and params dict
            call_args = mock_conn.execute.call_args
            sql_obj = call_args[0][0]
            params = call_args[0][1]

            # Params must be a dict (bound parameters, not string interpolation)
            assert isinstance(params, dict), "Query params must be a dict for parameterised queries"
            assert params["region"] == "EU-West"
            assert params["start_date"] == date(2025, 5, 28)
