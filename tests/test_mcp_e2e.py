"""End to end through the real MCP protocol: a client launches the server over stdio."""

import os
import sys

import anyio
import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

pytestmark = pytest.mark.db

EXPECTED_TOOLS = {
    "expense_summary",
    "category_breakdown",
    "spending_trend",
    "compare_periods",
    "search_transactions",
}


def _params(db) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "eil.server"],
        env={"EIL_READER_DSN": db.reader_dsn, "EIL_AUDIT_DSN": db.audit_dsn, "PATH": os.environ["PATH"]},
    )


def _session(db, body):
    async def go():
        async with Client(_params(db)) as client:
            return await body(client)

    return anyio.run(go)


def test_lists_five_read_only_tools_with_schemas(fixture_db):
    tools = _session(fixture_db, lambda c: c.list_tools()).tools
    assert {t.name for t in tools} == EXPECTED_TOOLS
    for t in tools:
        assert t.annotations.read_only_hint is True and t.annotations.destructive_hint is False
        assert t.input_schema["type"] == "object" and t.output_schema is not None
        assert t.description
        assert "ctx" not in t.input_schema["properties"]  # the MCP context is not a tool argument


def test_calls_return_structured_results_matching_expected_values(fixture_db):
    async def body(c):
        return [
            await c.call_tool("expense_summary", {"start_date": "2025-01-01", "end_date": "2025-03-31"}),
            await c.call_tool("category_breakdown", {"start_date": "2025-01-01", "end_date": "2025-03-31"}),
            await c.call_tool("spending_trend", {"start_date": "2025-01-01", "end_date": "2025-03-31"}),
            await c.call_tool("search_transactions", {"missing_receipt_only": True}),
        ]

    summary, breakdown, trend, search = _session(fixture_db, body)
    assert not any(r.is_error for r in (summary, breakdown, trend, search))
    assert summary.structured_content["total_amount"] == "8058.25"
    assert summary.structured_content["metric_version"] == "finance-metrics/1"
    assert breakdown.structured_content["categories"][0]["category"] == "Equipment"
    assert [p["change_pct"] for p in trend.structured_content["periods"]] == [None, "-84.69", "1198.54"]
    assert [t["expense_id"] for t in search.structured_content["transactions"]] == [9, 5, 2]


def test_invalid_requests_return_tool_errors_not_data(fixture_db):
    async def body(c):
        return [
            await c.call_tool("search_transactions", {"limit": 5000}),
            await c.call_tool("expense_summary", {"start_date": "2025-03-01", "end_date": "2025-01-01"}),
            await c.call_tool(
                "spending_trend", {"start_date": "2025-01-01", "end_date": "2025-03-01", "granularity": "hour"}
            ),
            await c.call_tool("category_breakdown", {"start_date": "2025-02-30", "end_date": "2025-03-01"}),
        ]

    results = _session(fixture_db, body)
    assert len(results) == 4
    for r in results:
        assert r.is_error and r.structured_content is None
        assert "Invalid input" in r.content[0].text


def test_server_refuses_to_start_without_configuration():
    async def go():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "eil.server"], env={"PATH": os.environ["PATH"]}
        )
        async with Client(params) as client:
            await client.list_tools()

    with pytest.raises(Exception):  # noqa: B017 - the subprocess exits with ConfigError
        anyio.run(go)


def test_correlation_ids_in_request_meta_reach_the_audit_log(fixture_db):
    with fixture_db.admin() as c:
        c.execute("TRUNCATE audit.tool_calls")

    async def body(c):
        meta = {"eil.run_id": "run-test-123", "eil.client_call_id": "toolu_abc"}
        ok = await c.call_tool(
            "expense_summary", {"start_date": "2025-01-01", "end_date": "2025-03-31"}, meta=meta
        )
        bad = await c.call_tool("search_transactions", {"limit": 0}, meta={"eil.run_id": "x'; DROP TABLE y; --"})
        return ok, bad

    ok, bad = _session(fixture_db, body)
    assert not ok.is_error and bad.is_error
    with fixture_db.admin() as c:
        rows = c.execute(
            "SELECT tool_name, status, run_id, client_call_id FROM audit.tool_calls ORDER BY called_at"
        ).fetchall()
    assert rows == [
        ("expense_summary", "ok", "run-test-123", "toolu_abc"),
        ("search_transactions", "invalid_input", None, None),  # unsafe id dropped, call still audited
    ]


def test_compare_periods_over_mcp(fixture_db):
    args = {
        "period_a_start": "2024-10-01",
        "period_a_end": "2024-12-31",
        "period_b_start": "2025-01-01",
        "period_b_end": "2025-03-31",
    }
    r = _session(fixture_db, lambda c: c.call_tool("compare_periods", args))
    sc = r.structured_content
    assert (sc["period_a"]["total_amount"], sc["period_b"]["total_amount"]) == ("999.99", "8058.25")
    assert (sc["change_amount"], sc["change_pct"]) == ("7058.26", "705.83")
