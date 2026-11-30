"""Business metrics against hand-computed expected values (see tests/fixture_data.py)."""

from datetime import date
from decimal import Decimal as D

import pytest

from eil.finance import metrics
from eil.finance import models as m

pytestmark = pytest.mark.db
Q1 = {"start_date": "2025-01-01", "end_date": "2025-03-31"}


def test_expense_summary_q1(reader):
    s = metrics.expense_summary(reader, m.ExpenseSummaryRequest(**Q1))
    assert s.transaction_count == 8
    assert s.total_amount == D("8058.25")
    assert s.average_amount == D("1007.28")
    assert s.largest_amount == D("5000.00")
    assert s.vendor_count == 6
    assert (s.missing_receipt_count, s.missing_receipt_amount) == (2, D("346.00"))


def test_expense_summary_category_is_case_insensitive(reader):
    s = metrics.expense_summary(reader, m.ExpenseSummaryRequest(**Q1, category="lab supplies"))
    assert s.category == "Lab Supplies"
    assert (s.transaction_count, s.total_amount) == (4, D("600.50"))
    assert (s.missing_receipt_count, s.missing_receipt_amount) == (1, D("300.50"))


def test_expense_summary_empty_range(reader):
    s = metrics.expense_summary(reader, m.ExpenseSummaryRequest(start_date="2023-01-01", end_date="2023-12-31"))
    assert (s.transaction_count, s.total_amount, s.average_amount, s.largest_amount) == (0, D("0.00"), None, None)


def test_unknown_category_is_refused_with_known_names(reader):
    with pytest.raises(metrics.InvalidInput, match="Known categories: .*Meals"):
        metrics.expense_summary(reader, m.ExpenseSummaryRequest(**Q1, category="Snacks"))


def test_category_breakdown_q1(reader):
    b = metrics.category_breakdown(reader, m.CategoryBreakdownRequest(**Q1))
    assert b.total_amount == D("8058.25")
    assert [(c.category, c.transaction_count, c.total_amount, c.share_pct) for c in b.categories] == [
        ("Equipment", 1, D("5000.00"), D("62.05")),
        ("Rent", 1, D("2400.00"), D("29.78")),
        ("Lab Supplies", 4, D("600.50"), D("7.45")),
        ("Meals", 2, D("57.75"), D("0.72")),
    ]
    assert sum(c.share_pct for c in b.categories) == D("100.00")


def test_category_breakdown_empty(reader):
    b = metrics.category_breakdown(
        reader, m.CategoryBreakdownRequest(start_date="2023-01-01", end_date="2023-01-31")
    )
    assert b.total_amount == D("0.00") and b.categories == []


def test_monthly_trend_q1(reader):
    t = metrics.spending_trend(reader, m.SpendingTrendRequest(**Q1))
    assert [(p.period_start, p.total_amount, p.change_pct, p.is_partial) for p in t.periods] == [
        (date(2025, 1, 1), D("2565.50"), None, False),
        (date(2025, 2, 1), D("392.75"), D("-84.69"), False),
        (date(2025, 3, 1), D("5100.00"), D("1198.54"), False),
    ]


def test_trend_flags_partial_periods_and_zero_fills(reader):
    t = metrics.spending_trend(reader, m.SpendingTrendRequest(start_date="2025-01-15", end_date="2025-05-15"))
    assert [p.is_partial for p in t.periods] == [True, False, False, False, True]
    jan, *_, may = t.periods
    assert jan.total_amount == D("2445.50")  # rows 2 and 3 only: 4550 + 240000
    assert (may.transaction_count, may.total_amount, may.change_pct) == (0, D("0.00"), D("-100.00"))


def test_quarterly_trend(reader):
    t = metrics.spending_trend(
        reader, m.SpendingTrendRequest(start_date="2024-10-01", end_date="2025-06-30", granularity="quarter")
    )
    assert [(p.period_start, p.total_amount, p.change_pct) for p in t.periods] == [
        (date(2024, 10, 1), D("999.99"), None),
        (date(2025, 1, 1), D("8058.25"), D("705.83")),
        (date(2025, 4, 1), D("99.00"), D("-98.77")),
    ]


def test_trend_for_one_category(reader):
    t = metrics.spending_trend(reader, m.SpendingTrendRequest(**Q1, category="Meals"))
    assert [p.total_amount for p in t.periods] == [D("45.50"), D("12.25"), D("0.00")]


def _ids(r):
    return [t.expense_id for t in r.transactions]


def test_search_missing_receipts_newest_first(reader):
    r = metrics.search_transactions(reader, m.TransactionSearchRequest(missing_receipt_only=True))
    assert _ids(r) == [9, 5, 2] and r.total_matches == 3 and not r.truncated


def test_search_vendor_substring_with_truncation(reader):
    r = metrics.search_transactions(reader, m.TransactionSearchRequest(vendor_contains="alpine", limit=2))
    assert _ids(r) == [8, 4] and (r.total_matches, r.returned, r.truncated) == (4, 2, True)
    assert r.transactions[0].vendor == "Alpine Scientific Supply"


def test_search_amount_range_is_inclusive(reader):
    r = metrics.search_transactions(reader, m.TransactionSearchRequest(min_amount="100.00", max_amount="300.50"))
    assert _ids(r) == [8, 5, 1]


def test_search_combined_filters(reader):
    r = metrics.search_transactions(
        reader, m.TransactionSearchRequest(category="meals", start_date="2025-01-01", end_date="2025-03-31")
    )
    assert _ids(r) == [6, 2]


def test_search_treats_wildcards_and_quotes_as_text(reader):
    for probe in ("%%", "_%", "'; DROP TABLE finance.expenses; --"):
        r = metrics.search_transactions(reader, m.TransactionSearchRequest(vendor_contains=probe))
        assert r.total_matches == 0
    assert reader.execute("SELECT count(*) FROM finance.expenses").fetchone()[0] == 10


def test_compare_periods_by_category(reader):
    c = metrics.compare_periods(
        reader,
        m.PeriodComparisonRequest(
            period_a_start="2025-01-01",
            period_a_end="2025-01-31",
            period_b_start="2025-02-01",
            period_b_end="2025-02-28",
            category="lab supplies",
        ),
    )
    assert c.category == "Lab Supplies"
    assert (c.period_a.total_amount, c.period_b.total_amount) == (D("120.00"), D("380.50"))
    assert (c.change_amount, c.change_pct) == (D("260.50"), D("217.08"))


def test_compare_periods_from_zero_has_no_percentage(reader):
    c = metrics.compare_periods(
        reader,
        m.PeriodComparisonRequest(
            period_a_start="2023-01-01",
            period_a_end="2023-12-31",
            period_b_start="2025-01-01",
            period_b_end="2025-03-31",
        ),
    )
    assert (c.period_a.total_amount, c.change_amount, c.change_pct) == (D("0.00"), D("8058.25"), None)
