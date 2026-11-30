"""Every tool call, including refusals and failures, is recorded."""

import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from eil.audit import result_sha256
from eil.config import ServerSettings
from eil.finance import metrics
from eil.finance import models as m
from eil.server import ToolRunner

pytestmark = pytest.mark.db


def _clear(db):
    with db.admin() as c:
        c.execute("TRUNCATE audit.tool_calls")


def test_successful_call_is_audited_with_result_hash(fixture_db, runner):
    _clear(fixture_db)
    args = {"start_date": "2025-01-01", "end_date": "2025-03-31", "category": None}
    result = runner.run("expense_summary", args, m.ExpenseSummaryRequest, metrics.expense_summary)
    [(tool, status, rows, logged_args, err, digest)] = fixture_db.audit_rows()
    assert (tool, status, rows, err) == ("expense_summary", "ok", 8, None)
    assert logged_args == {"start_date": "2025-01-01", "end_date": "2025-03-31", "category": None}
    assert digest == result_sha256(result.model_dump_json())


def test_invalid_input_is_refused_and_audited(fixture_db, runner):
    _clear(fixture_db)
    with pytest.raises(ToolError, match="limit"):
        runner.run("search_transactions", {"limit": 5000}, m.TransactionSearchRequest, metrics.search_transactions)
    [(tool, status, rows, _, err, digest)] = fixture_db.audit_rows()
    assert (tool, status, rows, digest) == ("search_transactions", "invalid_input", None, None)
    assert "less than or equal to 200" in err


def test_unknown_category_is_audited_as_invalid_input(fixture_db, runner):
    _clear(fixture_db)
    with pytest.raises(ToolError, match="Unknown category"):
        runner.run(
            "expense_summary",
            {"start_date": "2025-01-01", "end_date": "2025-01-31", "category": "Snacks"},
            m.ExpenseSummaryRequest,
            metrics.expense_summary,
        )
    assert fixture_db.audit_rows()[0][1] == "invalid_input"


def test_internal_error_is_audited_and_not_leaked(fixture_db, runner):
    _clear(fixture_db)

    def broken(conn, req):
        conn.execute("SELECT * FROM finance.no_such_table")

    with pytest.raises(ToolError) as exc:
        runner.run(
            "expense_summary",
            {"start_date": "2025-01-01", "end_date": "2025-01-31"},
            m.ExpenseSummaryRequest,
            broken,
        )
    assert "no_such_table" not in str(exc.value) and "audit call_id" in str(exc.value)
    [(_, status, _, _, err, _)] = fixture_db.audit_rows()
    assert status == "error" and "no_such_table" in err


def test_audit_failure_fails_closed(fixture_db):
    bad = ToolRunner(ServerSettings(reader_dsn=fixture_db.reader_dsn, audit_dsn=fixture_db.reader_dsn))
    with pytest.raises(ToolError, match="Audit log unavailable"):  # reader role cannot insert audit rows
        bad.run(
            "expense_summary",
            {"start_date": "2025-01-01", "end_date": "2025-01-31"},
            m.ExpenseSummaryRequest,
            metrics.expense_summary,
        )


def test_audit_arguments_are_json(fixture_db, runner):
    _clear(fixture_db)
    runner.run(
        "search_transactions",
        {"min_amount": "100.00", "limit": 3},
        m.TransactionSearchRequest,
        metrics.search_transactions,
    )
    logged = fixture_db.audit_rows()[0][3]
    assert json.loads(json.dumps(logged))["min_amount"] == "100.00"
