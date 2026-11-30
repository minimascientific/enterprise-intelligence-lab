"""The synthetic dataset is deterministic, plausible, and SQL agrees with an independent Python count."""

from collections import Counter
from datetime import date
from decimal import Decimal

import pytest

from eil.finance import metrics
from eil.finance import models as m
from eil.synthetic import CATEGORIES, generate


def test_generation_is_deterministic():
    assert generate() == generate()
    assert generate(seed=1) != generate()


def test_dataset_is_plausible():
    rows = generate()
    assert 500 < len(rows) < 1000
    assert {r.txn_date.year for r in rows} == {2024, 2025}
    assert all(r.amount_cents > 0 for r in rows)
    assert len({r.expense_id for r in rows}) == len(rows)
    assert {r.category_id for r in rows} == {c[0] for c in CATEGORIES}  # every category used
    missing = sum(r.receipt_ref is None for r in rows) / len(rows)
    assert 0.02 < missing < 0.15
    by_year = Counter(r.txn_date.year for r in rows)
    assert by_year[2025] >= by_year[2024]


@pytest.mark.db
def test_sql_metrics_match_independent_python_totals(synth_db):
    import psycopg

    rows = generate()
    for year in (2024, 2025):
        in_year = [r for r in rows if r.txn_date.year == year]
        with psycopg.connect(synth_db.reader_dsn) as conn:
            s = metrics.expense_summary(
                conn, m.ExpenseSummaryRequest(start_date=date(year, 1, 1), end_date=date(year, 12, 31))
            )
            b = metrics.category_breakdown(
                conn, m.CategoryBreakdownRequest(start_date=date(year, 1, 1), end_date=date(year, 12, 31))
            )
            t = metrics.spending_trend(
                conn, m.SpendingTrendRequest(start_date=date(year, 1, 1), end_date=date(year, 12, 31))
            )
        cents = sum(r.amount_cents for r in in_year)
        assert s.transaction_count == len(in_year)
        assert s.total_amount == Decimal(cents) / 100
        assert s.missing_receipt_count == sum(r.receipt_ref is None for r in in_year)
        assert b.total_amount == s.total_amount == sum(p.total_amount for p in t.periods)
        assert sum(c.transaction_count for c in b.categories) == len(in_year)
        assert len(t.periods) == 12
