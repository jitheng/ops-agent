"""
tests/test_tool_scoping.py — Per-agent tool scoping unit tests.

Verifies that:
1. Coordinator has zero tools bound
2. Retrieval Specialist has only get_policy
3. Data Analyst has only query_orders
4. Safety Reviewer has only escalate_to_human
"""

import pytest
from unittest.mock import patch, MagicMock


class TestCoordinatorToolScoping:
    def test_coordinator_has_no_tools(self):
        """Coordinator must be bound with an empty tools list."""
        with patch("agent.nodes.coordinator.load_model_for_role") as mock_load:
            mock_llm = MagicMock()
            mock_load.return_value = mock_llm
            mock_llm.bind_tools.return_value = mock_llm

            from agent.nodes.coordinator import coordinator_node

            state = {
                "query": "What is the refund SLA?",
                "history": [],
                "plan": [],
                "retrieved": [],
                "data": [],
                "draft_answer": "",
                "safety_verdict": {},
                "iteration": 0,
                "tool_calls_used": 0,
                "trace_id": "test-001",
                "user_id_hash": "abc123",
                "region": "EU-West",
            }

            mock_llm.invoke.return_value = MagicMock(
                content='{"subtasks": [{"id": 0, "type": "policy_lookup", "payload": {"topic": "refund SLA", "region": "EU-West"}, "depends_on": []}]}'
            )
            coordinator_node(state)

            # bind_tools must have been called with an empty list
            mock_llm.bind_tools.assert_called_with([])

    def test_coordinator_mutation_refusal(self):
        """Coordinator must refuse queries containing mutation verbs without LLM call."""
        from agent.nodes.coordinator import coordinator_node

        for verb in ["cancel", "delete", "update", "modify", "drop"]:
            state = {
                "query": f"Please {verb} order #1234",
                "history": [],
                "plan": [],
                "retrieved": [],
                "data": [],
                "draft_answer": "",
                "safety_verdict": {},
                "iteration": 0,
                "tool_calls_used": 0,
                "trace_id": "test-002",
                "user_id_hash": "abc123",
                "region": "EU-West",
            }

            with patch("agent.nodes.coordinator.load_model_for_role") as mock_load:
                mock_load.return_value = MagicMock()
                result = coordinator_node(state)

            assert result.get("plan") == [], f"Plan should be empty for verb '{verb}'"
            assert result.get("draft_answer"), f"Should have a refusal message for verb '{verb}'"
            assert "read-only" in result["draft_answer"].lower() or "cannot" in result["draft_answer"].lower()


class TestRetrievalToolScoping:
    def test_retrieval_bound_to_get_policy_only(self):
        """Retrieval Specialist must be bound with only get_policy."""
        with patch("agent.nodes.retrieval.load_model_for_role") as mock_load:
            from agent.tools.get_policy import get_policy
            mock_llm = MagicMock()
            mock_load.return_value = mock_llm
            mock_llm.bind_tools.return_value = mock_llm

            mock_llm.invoke.return_value = MagicMock(
                tool_calls=[],
                content=""
            )

            from agent.nodes.retrieval import retrieval_node

            state = {
                "query": "What is the refund SLA?",
                "plan": [{"id": 0, "type": "policy_lookup", "payload": {"topic": "refund SLA", "region": "EU-West"}, "depends_on": []}],
                "retrieved": [],
                "data": [],
                "draft_answer": "",
                "safety_verdict": {},
                "iteration": 0,
                "tool_calls_used": 0,
                "trace_id": "test-003",
                "user_id_hash": "abc123",
                "region": "EU-West",
                "history": [],
            }

            retrieval_node(state)

            call_args = mock_llm.bind_tools.call_args[0][0]
            assert len(call_args) == 1
            assert call_args[0].name == "get_policy"


class TestDataAnalystToolScoping:
    def test_data_analyst_bound_to_query_orders_only(self):
        """Data Analyst must be bound with only query_orders."""
        with patch("agent.nodes.data_analyst.load_model_for_role") as mock_load:
            from agent.tools.query_orders import query_orders
            mock_llm = MagicMock()
            mock_load.return_value = mock_llm
            mock_llm.bind_tools.return_value = mock_llm

            mock_llm.invoke.return_value = MagicMock(
                tool_calls=[],
                content=""
            )

            from agent.nodes.data_analyst import data_analyst_node

            state = {
                "query": "How many orders failed yesterday in EU-West?",
                "plan": [{"id": 0, "type": "data_query", "payload": {"region": "EU-West", "start_date": "2025-05-30", "end_date": "2025-05-30"}, "depends_on": []}],
                "retrieved": [],
                "data": [],
                "draft_answer": "",
                "safety_verdict": {},
                "iteration": 0,
                "tool_calls_used": 0,
                "trace_id": "test-004",
                "user_id_hash": "abc123",
                "region": "EU-West",
                "history": [],
            }

            with patch("agent.tools.query_orders._run_query", return_value={"rows": [], "summary": "No data", "filter_applied": {}, "row_count": 0}), \
                 patch.dict("os.environ", {"NEON_DATABASE_URL": "postgresql+psycopg://u:p@host/db"}):
                data_analyst_node(state)

            call_args = mock_llm.bind_tools.call_args[0][0]
            assert len(call_args) == 1
            assert call_args[0].name == "query_orders"


class TestSafetyReviewerToolScoping:
    def test_safety_bound_to_escalate_only(self):
        """Safety Reviewer must be bound with only escalate_to_human."""
        with patch("agent.nodes.safety_reviewer.load_model_for_role") as mock_load:
            mock_llm = MagicMock()
            mock_load.return_value = mock_llm
            mock_llm.bind_tools.return_value = mock_llm

            mock_llm.invoke.return_value = MagicMock(
                tool_calls=[],
                content='{"approved": true, "reasons": [], "redacted_answer": "test", "escalate": false}'
            )

            from agent.nodes.safety_reviewer import safety_reviewer_node

            state = {
                "query": "What is the refund SLA?",
                "draft_answer": "The refund SLA is 5 business days per refund_sla.md.",
                "retrieved": [],
                "data": [],
                "plan": [],
                "safety_verdict": {},
                "iteration": 0,
                "tool_calls_used": 0,
                "trace_id": "test-005",
                "user_id_hash": "abc123",
                "region": "EU-West",
                "history": [],
            }

            safety_reviewer_node(state)

            call_args = mock_llm.bind_tools.call_args[0][0]
            assert len(call_args) == 1
            assert call_args[0].name == "escalate_to_human"


class TestMutationGuard:
    def test_query_orders_rejects_mutation_verbs(self):
        """query_orders tool must reject filter args containing mutation verbs."""
        from agent.tools.query_orders import query_orders

        # Passing a mutation verb in status field
        result = query_orders.invoke({
            "region": "EU-West",
            "start_date": "2025-05-28",
            "end_date": "2025-05-28",
            "status": "delete",
        })

        assert result["row_count"] == 0
        assert "mutation" in result["summary"].lower() or "refused" in result["summary"].lower()
