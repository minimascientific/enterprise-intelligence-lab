"""Validated tool inputs and structured outputs (the MCP tool contracts).

Inputs are checked here before any SQL runs. Money is `Decimal` with two places (it
serialises as a JSON string such as "1234.56", so no binary floating point reaches the client).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

METRIC_VERSION = "finance-metrics/1"
MAX_RANGE_DAYS = 3 * 366
MAX_SEARCH_LIMIT = 200

Money = Annotated[Decimal, Field(max_digits=14, decimal_places=2)]
CategoryName = Annotated[str, Field(min_length=1, max_length=60)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)


def _check_range(start: date | None, end: date | None) -> None:
    if start and end:
        if start > end:
            raise ValueError("start_date must be on or before end_date")
        if (end - start).days > MAX_RANGE_DAYS:
            raise ValueError(f"date range may not exceed {MAX_RANGE_DAYS} days")


class DateRange(_Strict):
    start_date: date = Field(description="First day included (YYYY-MM-DD)")
    end_date: date = Field(description="Last day included (YYYY-MM-DD)")

    @model_validator(mode="after")
    def _range(self):
        _check_range(self.start_date, self.end_date)
        return self


# ---------- requests ----------


class ExpenseSummaryRequest(DateRange):
    category: CategoryName | None = None


class CategoryBreakdownRequest(DateRange):
    pass


class SpendingTrendRequest(DateRange):
    granularity: Literal["month", "quarter"] = "month"
    category: CategoryName | None = None


class PeriodComparisonRequest(_Strict):
    period_a_start: date
    period_a_end: date
    period_b_start: date
    period_b_end: date
    category: CategoryName | None = None

    @model_validator(mode="after")
    def _ranges(self):
        _check_range(self.period_a_start, self.period_a_end)
        _check_range(self.period_b_start, self.period_b_end)
        return self


class TransactionSearchRequest(_Strict):
    start_date: date | None = None
    end_date: date | None = None
    vendor_contains: Annotated[str, Field(min_length=2, max_length=80)] | None = None
    category: CategoryName | None = None
    min_amount: Annotated[Money, Field(ge=0)] | None = None
    max_amount: Annotated[Money, Field(ge=0)] | None = None
    missing_receipt_only: bool = False
    limit: Annotated[int, Field(ge=1, le=MAX_SEARCH_LIMIT)] = 25

    @model_validator(mode="after")
    def _checks(self):
        _check_range(self.start_date, self.end_date)
        if self.min_amount is not None and self.max_amount is not None and self.min_amount > self.max_amount:
            raise ValueError("min_amount must not exceed max_amount")
        return self


# ---------- responses ----------


class _Result(BaseModel):
    currency: Literal["USD"] = "USD"
    metric_version: str = METRIC_VERSION
    source: str = "finance.expenses"


class ExpenseSummary(_Result):
    start_date: date
    end_date: date
    category: str | None
    transaction_count: int
    total_amount: Money
    average_amount: Money | None
    largest_amount: Money | None
    vendor_count: int
    missing_receipt_count: int
    missing_receipt_amount: Money


class CategoryLine(BaseModel):
    category: str
    transaction_count: int
    total_amount: Money
    share_pct: Decimal = Field(description="Share of total spend in the range, percent, 2 dp")


class CategoryBreakdown(_Result):
    start_date: date
    end_date: date
    total_amount: Money
    categories: list[CategoryLine]


class TrendPoint(BaseModel):
    period_start: date
    is_partial: bool = Field(description="True when the requested range covers only part of the period")
    transaction_count: int
    total_amount: Money
    change_pct: Decimal | None = Field(description="Change vs previous period, percent; null if not defined")


class SpendingTrend(_Result):
    start_date: date
    end_date: date
    granularity: Literal["month", "quarter"]
    category: str | None
    periods: list[TrendPoint]


class PeriodTotal(BaseModel):
    start_date: date
    end_date: date
    transaction_count: int
    total_amount: Money


class PeriodComparison(_Result):
    category: str | None
    period_a: PeriodTotal
    period_b: PeriodTotal
    change_amount: Money = Field(description="period_b total minus period_a total")
    change_pct: Decimal | None = Field(description="100 * change / period_a total, 2 dp; null if period_a is 0")


class Transaction(BaseModel):
    expense_id: int
    txn_date: date
    vendor: str
    category: str
    account: str
    amount: Money
    description: str
    receipt_ref: str | None


class TransactionSearchResult(_Result):
    total_matches: int
    returned: int
    truncated: bool
    transactions: list[Transaction]
