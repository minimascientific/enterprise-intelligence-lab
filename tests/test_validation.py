"""Input validation: rejected before any SQL runs. No database needed."""

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from eil.finance import models as m


def test_valid_range_accepted():
    r = m.ExpenseSummaryRequest(start_date="2025-01-01", end_date="2025-03-31", category="  Meals ")
    assert r.start_date == date(2025, 1, 1) and r.category == "Meals"


@pytest.mark.parametrize(
    "model, args, fragment",
    [
        (m.ExpenseSummaryRequest, {"start_date": "2025-03-01", "end_date": "2025-01-01"}, "on or before"),
        (m.ExpenseSummaryRequest, {"start_date": "2020-01-01", "end_date": "2025-01-01"}, "may not exceed"),
        (m.ExpenseSummaryRequest, {"start_date": "2025-13-01", "end_date": "2025-12-31"}, "date"),
        (m.ExpenseSummaryRequest, {"start_date": "2025-01-01", "end_date": "2025-12-31", "sql": "x"}, "Extra"),
        (
            m.SpendingTrendRequest,
            {"start_date": "2025-01-01", "end_date": "2025-12-31", "granularity": "day"},
            "month",
        ),
        (m.TransactionSearchRequest, {"limit": 0}, "greater than or equal"),
        (m.TransactionSearchRequest, {"limit": 201}, "less than or equal"),
        (m.TransactionSearchRequest, {"min_amount": "10", "max_amount": "5"}, "must not exceed"),
        (m.TransactionSearchRequest, {"min_amount": "-1"}, "greater than or equal"),
        (m.TransactionSearchRequest, {"min_amount": "1.001"}, "decimal places"),
        (m.TransactionSearchRequest, {"vendor_contains": "a"}, "at least 2"),
        (m.TransactionSearchRequest, {"category": ""}, "at least 1"),
    ],
)
def test_invalid_inputs_rejected(model, args, fragment):
    with pytest.raises(ValidationError) as exc:
        model.model_validate(args)
    assert fragment in str(exc.value)


def test_amounts_are_exact_decimals():
    r = m.TransactionSearchRequest(min_amount="100.10")
    assert r.min_amount == Decimal("100.10")
