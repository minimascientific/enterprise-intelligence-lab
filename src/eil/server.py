"""MCP server: read-only financial analytics tools over PostgreSQL.

Run over stdio (how Claude Desktop, Claude Code and the demo client launch it):

    uv run eil-mcp

The model, or any MCP client, can only *request* one of five tools with typed arguments.
This process validates the arguments, runs fixed SQL as a read-only role, records the call
through an insert-only audit role, and returns a typed result.
"""

from __future__ import annotations

import re
import sys
import time
from collections.abc import Callable
from typing import Annotated, TypeVar

import psycopg
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import BaseModel, Field, ValidationError

from eil.audit import AuditLogger, result_sha256
from eil.config import ServerSettings
from eil.finance import metrics
from eil.finance import models as m

R = TypeVar("R", bound=BaseModel)
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


def _validation_message(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors():
        loc = ".".join(str(x) for x in err["loc"]) or "request"
        parts.append(f"{loc}: {err['msg']}")
    return "Invalid input. " + "; ".join(parts)


def _row_count(result: BaseModel) -> int:
    for attr in ("transactions", "categories", "periods"):
        if hasattr(result, attr):
            return len(getattr(result, attr))
    if hasattr(result, "period_a"):
        return 2
    return getattr(result, "transaction_count", 1)


# Correlation ids an MCP client may attach in the request's `_meta` (see docs/architecture.md).
META_RUN_ID = "eil.run_id"
META_CALL_ID = "eil.client_call_id"
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def correlation_from(ctx: Context | None) -> dict[str, str | None]:
    """Read client-supplied correlation ids, keeping only short, safe identifiers."""
    meta = {}
    try:
        meta = dict(ctx.request_context.meta or {}) if ctx is not None else {}
    except (AttributeError, LookupError, ValueError):
        meta = {}

    def clean(key: str) -> str | None:
        value = meta.get(key)
        return value if isinstance(value, str) and _SAFE_ID.match(value) else None

    return {"run_id": clean(META_RUN_ID), "client_call_id": clean(META_CALL_ID)}


AUDIT_UNAVAILABLE = "Audit log unavailable: the request was not answered (fail closed). Try again later."


class ToolRunner:
    """Validate -> execute (read-only) -> audit -> return. One code path for every tool."""

    def __init__(self, settings: ServerSettings):
        self.settings = settings
        self.audit = AuditLogger(settings.audit_dsn, settings.server_name)

    def _audit(self, **fields) -> object:
        """Write one audit row, or refuse the call: no audit record, no data (fail closed)."""
        try:
            return self.audit.record(**fields)
        except Exception as exc:
            print(f"eil-mcp: audit write failed: {type(exc).__name__}", file=sys.stderr)
            raise ToolError(AUDIT_UNAVAILABLE) from None

    def run(
        self,
        tool: str,
        args: dict,
        request_model: type[BaseModel],
        fn: Callable[[psycopg.Connection, BaseModel], R],
        correlation: dict[str, str | None] | None = None,
    ) -> R:
        started = time.monotonic()
        corr = correlation or {}

        def elapsed() -> int:
            return int((time.monotonic() - started) * 1000)

        try:
            req = request_model.model_validate(args)
        except ValidationError as exc:
            msg = _validation_message(exc)
            self._audit(
                **corr,
                tool_name=tool,
                arguments=args,
                status="invalid_input",
                duration_ms=elapsed(),
                error_message=msg,
            )
            raise ToolError(msg) from None

        clean_args = req.model_dump(mode="json")
        try:
            with psycopg.connect(self.settings.reader_dsn) as conn:
                conn.read_only = True  # belt and braces: the role is read-only by default too
                result = fn(conn, req)
        except metrics.InvalidInput as exc:
            self._audit(
                **corr,
                tool_name=tool,
                arguments=clean_args,
                status="invalid_input",
                duration_ms=elapsed(),
                error_message=str(exc),
            )
            raise ToolError(f"Invalid input. {exc}") from None
        except Exception as exc:
            call_id = self._audit(
                **corr,
                tool_name=tool,
                arguments=clean_args,
                status="error",
                duration_ms=elapsed(),
                error_message=f"{type(exc).__name__}: {exc}",
            )
            # Do not leak SQL or connection details to the client.
            raise ToolError(f"Internal error while running {tool}; audit call_id {call_id}.") from None

        payload = result.model_dump_json()
        self._audit(
            **corr,
            tool_name=tool,
            arguments=clean_args,
            status="ok",
            duration_ms=elapsed(),
            row_count=_row_count(result),
            result_hash=result_sha256(payload),
        )
        return result


INSTRUCTIONS = """\
Read-only financial analytics for a small business (synthetic demo data: fictional company
Bristlecone Analytical LLC, January 2024 to December 2025). All amounts are USD.
Metrics are computed by fixed SQL; definitions are versioned (metric_version in each result).
Tools cannot modify data. Use category_breakdown first if you do not know the category names.
"""

# Tool signatures accept plain strings, with the allowed format advertised in the JSON schema.
# Strict validation happens in one place, eil.finance.models, so every refusal is audited.
# (Type mismatches such as a string for `limit` are still rejected by the SDK before that.)
DateArg = Annotated[str, Field(description="YYYY-MM-DD", json_schema_extra={"format": "date"})]
OptDateArg = Annotated[str | None, Field(description="YYYY-MM-DD", json_schema_extra={"format": "date"})]
Granularity = Annotated[
    str, Field(description="'month' or 'quarter'", json_schema_extra={"enum": ["month", "quarter"]})
]
Category = Annotated[str | None, Field(description="Exact category name, case-insensitive")]


def build_server(settings: ServerSettings | None = None) -> MCPServer:
    settings = settings or ServerSettings.from_env()
    runner = ToolRunner(settings)
    server = MCPServer(settings.server_name, instructions=INSTRUCTIONS, version="0.2.0")

    @server.tool(annotations=READ_ONLY)
    def expense_summary(
        start_date: DateArg, end_date: DateArg, category: Category = None, ctx: Context | None = None
    ) -> m.ExpenseSummary:
        """Total, count, average and largest expense, vendor count and missing receipts for a date range
        (inclusive), optionally for one category."""
        return runner.run(
            "expense_summary",
            {"start_date": start_date, "end_date": end_date, "category": category},
            m.ExpenseSummaryRequest,
            metrics.expense_summary,
            correlation_from(ctx),
        )

    @server.tool(annotations=READ_ONLY)
    def category_breakdown(
        start_date: DateArg, end_date: DateArg, ctx: Context | None = None
    ) -> m.CategoryBreakdown:
        """Spend per category for a date range (inclusive), largest first, with each category's share."""
        return runner.run(
            "category_breakdown",
            {"start_date": start_date, "end_date": end_date},
            m.CategoryBreakdownRequest,
            metrics.category_breakdown,
            correlation_from(ctx),
        )

    @server.tool(annotations=READ_ONLY)
    def spending_trend(
        start_date: DateArg,
        end_date: DateArg,
        granularity: Granularity = "month",
        category: Category = None,
        ctx: Context | None = None,
    ) -> m.SpendingTrend:
        """Spend per month or quarter with period-over-period change. Periods with no spend are
        included as zero; periods only partly inside the range are flagged is_partial."""
        return runner.run(
            "spending_trend",
            {"start_date": start_date, "end_date": end_date, "granularity": granularity, "category": category},
            m.SpendingTrendRequest,
            metrics.spending_trend,
            correlation_from(ctx),
        )

    @server.tool(annotations=READ_ONLY)
    def compare_periods(
        period_a_start: DateArg,
        period_a_end: DateArg,
        period_b_start: DateArg,
        period_b_end: DateArg,
        category: Category = None,
        ctx: Context | None = None,
    ) -> m.PeriodComparison:
        """Compare total spend between two date ranges (period A = baseline, period B = comparison),
        optionally for one category. Returns both totals, the change in USD and the change in percent,
        all computed deterministically. Use this instead of calculating differences yourself."""
        return runner.run(
            "compare_periods",
            {
                "period_a_start": period_a_start,
                "period_a_end": period_a_end,
                "period_b_start": period_b_start,
                "period_b_end": period_b_end,
                "category": category,
            },
            m.PeriodComparisonRequest,
            metrics.compare_periods,
            correlation_from(ctx),
        )

    @server.tool(annotations=READ_ONLY)
    def search_transactions(
        start_date: OptDateArg = None,
        end_date: OptDateArg = None,
        vendor_contains: Annotated[str | None, Field(description="Case-insensitive substring of vendor")] = None,
        category: Category = None,
        min_amount: Annotated[str | None, Field(description="Minimum amount in USD, e.g. '500.00'")] = None,
        max_amount: Annotated[str | None, Field(description="Maximum amount in USD")] = None,
        missing_receipt_only: bool = False,
        limit: Annotated[int, Field(description=f"1 to {m.MAX_SEARCH_LIMIT}")] = 25,
        ctx: Context | None = None,
    ) -> m.TransactionSearchResult:
        """Find individual expenses by date, vendor, category, amount range or missing receipt.
        Newest first. total_matches and truncated tell you whether more rows exist than returned."""
        return runner.run(
            "search_transactions",
            {
                "start_date": start_date,
                "end_date": end_date,
                "vendor_contains": vendor_contains,
                "category": category,
                "min_amount": min_amount,
                "max_amount": max_amount,
                "missing_receipt_only": missing_receipt_only,
                "limit": limit,
            },
            m.TransactionSearchRequest,
            metrics.search_transactions,
            correlation_from(ctx),
        )

    return server


def main() -> None:
    build_server().run("stdio")


if __name__ == "__main__":
    main()
