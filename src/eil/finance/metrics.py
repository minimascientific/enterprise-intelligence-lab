"""Deterministic business metrics: fixed, parameterised SQL. No generated SQL.

Each function takes a read-only connection and a validated request, and returns a typed result.
Definitions (also in docs/metrics.md):

- total_amount            sum(amount_cents) / 100 over expenses with start_date <= txn_date <= end_date
- average_amount          total / count, rounded half away from zero to the cent
- missing_receipt_*       expenses whose receipt_ref IS NULL
- share_pct               100 * category total / range total, rounded to 2 dp
- change_pct              100 * (this period - previous period) / previous period, 2 dp;
                          null for the first period or when the previous period is 0
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from eil.finance import models as m

CENT = Decimal("0.01")


class InvalidInput(ValueError):
    """A request that is well-formed but refers to something that does not exist."""


def usd(cents: int | None) -> Decimal | None:
    return None if cents is None else (Decimal(cents) / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def known_categories(conn: psycopg.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT name FROM finance.categories ORDER BY name").fetchall()]


def _category_id(conn: psycopg.Connection, name: str | None) -> int | None:
    if name is None:
        return None
    row = conn.execute(
        "SELECT category_id FROM finance.categories WHERE lower(name) = lower(%s)", (name,)
    ).fetchone()
    if row is None:
        raise InvalidInput(f"Unknown category {name!r}. Known categories: {', '.join(known_categories(conn))}")
    return row[0]


def _canonical_category(conn: psycopg.Connection, cid: int | None) -> str | None:
    if cid is None:
        return None
    return conn.execute("SELECT name FROM finance.categories WHERE category_id = %s", (cid,)).fetchone()[0]


SUMMARY_SQL = """
SELECT count(*)                                              AS n,
       coalesce(sum(amount_cents), 0)                        AS total,
       round(avg(amount_cents))::bigint                      AS avg,
       max(amount_cents)                                     AS max,
       count(DISTINCT vendor_id)                             AS vendors,
       count(*) FILTER (WHERE receipt_ref IS NULL)           AS missing_n,
       coalesce(sum(amount_cents) FILTER (WHERE receipt_ref IS NULL), 0) AS missing_total
FROM finance.expenses
WHERE txn_date BETWEEN %(start)s AND %(end)s
  AND (%(cid)s::smallint IS NULL OR category_id = %(cid)s::smallint)
"""


def expense_summary(conn: psycopg.Connection, req: m.ExpenseSummaryRequest) -> m.ExpenseSummary:
    cid = _category_id(conn, req.category)
    with conn.cursor(row_factory=dict_row) as cur:
        r = cur.execute(SUMMARY_SQL, {"start": req.start_date, "end": req.end_date, "cid": cid}).fetchone()
    return m.ExpenseSummary(
        start_date=req.start_date,
        end_date=req.end_date,
        category=_canonical_category(conn, cid),
        transaction_count=r["n"],
        total_amount=usd(r["total"]),
        average_amount=usd(r["avg"]),
        largest_amount=usd(r["max"]),
        vendor_count=r["vendors"],
        missing_receipt_count=r["missing_n"],
        missing_receipt_amount=usd(r["missing_total"]),
    )


BREAKDOWN_SQL = """
WITH per_cat AS (
    SELECT c.name, count(*) AS n, sum(e.amount_cents) AS total
    FROM finance.expenses e JOIN finance.categories c USING (category_id)
    WHERE e.txn_date BETWEEN %(start)s AND %(end)s
    GROUP BY c.name
)
SELECT name, n, total,
       round(100.0 * total / sum(total) OVER (), 2) AS share_pct,
       sum(total) OVER ()                           AS grand_total
FROM per_cat
ORDER BY total DESC, name
"""


def category_breakdown(conn: psycopg.Connection, req: m.CategoryBreakdownRequest) -> m.CategoryBreakdown:
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(BREAKDOWN_SQL, {"start": req.start_date, "end": req.end_date}).fetchall()
    return m.CategoryBreakdown(
        start_date=req.start_date,
        end_date=req.end_date,
        total_amount=usd(int(rows[0]["grand_total"]) if rows else 0),
        categories=[
            m.CategoryLine(
                category=r["name"],
                transaction_count=r["n"],
                total_amount=usd(r["total"]),
                share_pct=r["share_pct"],
            )
            for r in rows
        ],
    )


# granularity is a Literal validated by Pydantic and passed as a bound parameter, never spliced.
TREND_SQL = """
WITH step AS (
    SELECT CASE %(g)s WHEN 'quarter' THEN interval '3 months' ELSE interval '1 month' END AS len
),
periods AS (
    SELECT generate_series(date_trunc(%(g)s, %(start)s::date),
                           date_trunc(%(g)s, %(end)s::date),
                           (SELECT len FROM step))::date AS period_start
),
totals AS (
    SELECT date_trunc(%(g)s, txn_date)::date AS period_start, count(*) AS n, sum(amount_cents) AS total
    FROM finance.expenses
    WHERE txn_date BETWEEN %(start)s AND %(end)s
      AND (%(cid)s::smallint IS NULL OR category_id = %(cid)s::smallint)
    GROUP BY 1
)
SELECT p.period_start,
       (p.period_start < %(start)s::date
        OR (p.period_start + (SELECT len FROM step) - interval '1 day')::date > %(end)s::date) AS is_partial,
       coalesce(t.n, 0)     AS n,
       coalesce(t.total, 0) AS total
FROM periods p LEFT JOIN totals t USING (period_start)
ORDER BY p.period_start
"""


def spending_trend(conn: psycopg.Connection, req: m.SpendingTrendRequest) -> m.SpendingTrend:
    cid = _category_id(conn, req.category)
    params = {"g": req.granularity, "start": req.start_date, "end": req.end_date, "cid": cid}
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(TREND_SQL, params).fetchall()
    points: list[m.TrendPoint] = []
    prev: int | None = None
    for r in rows:
        change = None
        if prev:  # None or 0 -> undefined
            change = (Decimal(100) * (r["total"] - prev) / prev).quantize(CENT, rounding=ROUND_HALF_UP)
        points.append(
            m.TrendPoint(
                period_start=r["period_start"],
                is_partial=r["is_partial"],
                transaction_count=r["n"],
                total_amount=usd(r["total"]),
                change_pct=change,
            )
        )
        prev = r["total"]
    return m.SpendingTrend(
        start_date=req.start_date,
        end_date=req.end_date,
        granularity=req.granularity,
        category=_canonical_category(conn, cid),
        periods=points,
    )


COMPARE_SQL = """
SELECT count(*) AS n, coalesce(sum(amount_cents), 0) AS total
FROM finance.expenses
WHERE txn_date BETWEEN %(start)s AND %(end)s
  AND (%(cid)s::smallint IS NULL OR category_id = %(cid)s::smallint)
"""


def compare_periods(conn: psycopg.Connection, req: m.PeriodComparisonRequest) -> m.PeriodComparison:
    cid = _category_id(conn, req.category)
    totals = []
    for start, end in ((req.period_a_start, req.period_a_end), (req.period_b_start, req.period_b_end)):
        n, total = conn.execute(COMPARE_SQL, {"start": start, "end": end, "cid": cid}).fetchone()
        totals.append((start, end, n, int(total)))
    (_, _, _, a_total), (_, _, _, b_total) = totals
    change_pct = None
    if a_total:
        change_pct = (Decimal(100) * (b_total - a_total) / a_total).quantize(CENT, rounding=ROUND_HALF_UP)
    period_a, period_b = (
        m.PeriodTotal(start_date=s, end_date=e, transaction_count=n, total_amount=usd(t)) for s, e, n, t in totals
    )
    return m.PeriodComparison(
        category=_canonical_category(conn, cid),
        period_a=period_a,
        period_b=period_b,
        change_amount=usd(b_total - a_total),
        change_pct=change_pct,
    )


SEARCH_BASE = sql.SQL("""
SELECT e.expense_id, e.txn_date, v.name AS vendor, c.name AS category, a.name AS account,
       e.amount_cents, e.description, e.receipt_ref, count(*) OVER () AS total_matches
FROM finance.expenses e
JOIN finance.vendors v USING (vendor_id)
JOIN finance.categories c ON c.category_id = e.category_id
JOIN finance.accounts a USING (account_id)
WHERE {where}
ORDER BY e.txn_date DESC, e.expense_id DESC
LIMIT %(limit)s
""")


def search_transactions(conn: psycopg.Connection, req: m.TransactionSearchRequest) -> m.TransactionSearchResult:
    # Every clause is a constant string; user values only ever travel as bound parameters.
    clauses = [sql.SQL("TRUE")]
    params: dict = {"limit": req.limit}
    if req.start_date:
        clauses.append(sql.SQL("e.txn_date >= %(start)s"))
        params["start"] = req.start_date
    if req.end_date:
        clauses.append(sql.SQL("e.txn_date <= %(end)s"))
        params["end"] = req.end_date
    if req.vendor_contains:
        clauses.append(sql.SQL("position(lower(%(vendor)s) in lower(v.name)) > 0"))
        params["vendor"] = req.vendor_contains
    if req.category:
        clauses.append(sql.SQL("e.category_id = %(cid)s"))
        params["cid"] = _category_id(conn, req.category)
    if req.min_amount is not None:
        clauses.append(sql.SQL("e.amount_cents >= %(min_c)s"))
        params["min_c"] = int(req.min_amount * 100)
    if req.max_amount is not None:
        clauses.append(sql.SQL("e.amount_cents <= %(max_c)s"))
        params["max_c"] = int(req.max_amount * 100)
    if req.missing_receipt_only:
        clauses.append(sql.SQL("e.receipt_ref IS NULL"))
    query = SEARCH_BASE.format(where=sql.SQL(" AND ").join(clauses))
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(query, params).fetchall()
    total = rows[0]["total_matches"] if rows else 0
    return m.TransactionSearchResult(
        total_matches=total,
        returned=len(rows),
        truncated=total > len(rows),
        transactions=[
            m.Transaction(
                expense_id=r["expense_id"],
                txn_date=r["txn_date"],
                vendor=r["vendor"],
                category=r["category"],
                account=r["account"],
                amount=usd(r["amount_cents"]),
                description=r["description"],
                receipt_ref=r["receipt_ref"],
            )
            for r in rows
        ],
    )
