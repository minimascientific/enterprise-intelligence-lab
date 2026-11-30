"""Regression tests for the two grounding false positives seen in the first live Claude run.

Live run, 2026-11-30, commit 985fab3: 6 of 8 live scenarios passed. S4 and S6 were withheld as
"ungrounded" although every financial figure was correct:
- S4 rejected "202501" (inside the receipt reference RCPT-202501-00351) and "$1,000" (the
  min_amount Claude itself queried with, stated as "over $1,000").
- S6 rejected "202503" (receipt references) and "4417" (the account "Business Visa 4417").

The tool results below are copied from those live reports (synthetic data). The answers are
reconstructed from the figures the reports list, because a withheld answer is not stored.
The second half of the file checks that invented figures are still caught.
"""

import pytest

from eil.agent import grounding

S4_TREND = {
    "metric_version": "finance-metrics/1",
    "periods": [
        {"period_start": "2025-01-01", "transaction_count": 25, "total_amount": "22042.03", "change_pct": None},
        {"period_start": "2025-02-01", "transaction_count": 29, "total_amount": "9973.76", "change_pct": "-54.75"},
        {
            "period_start": "2025-06-01",
            "transaction_count": 37,
            "total_amount": "17915.87",
            "change_pct": "101.47",
        },
    ],
}
S4_BREAKDOWN = {
    "total_amount": "22042.03",
    "categories": [
        {"category": "Equipment", "transaction_count": 1, "total_amount": "10227.73", "share_pct": "46.40"},
        {"category": "Lab Supplies", "transaction_count": 9, "total_amount": "6206.57", "share_pct": "28.16"},
        {"category": "Rent", "transaction_count": 1, "total_amount": "2520.00", "share_pct": "11.43"},
    ],
}
S4_SEARCH = {
    "total_matches": 4,
    "returned": 4,
    "truncated": False,
    "transactions": [
        {
            "expense_id": 351,
            "txn_date": "2025-01-29",
            "vendor": "Meridian Instruments",
            "category": "Equipment",
            "account": "Operating Checking",
            "amount": "10227.73",
            "description": "Instrument purchase",
            "receipt_ref": "RCPT-202501-00351",
        },
        {
            "expense_id": 341,
            "txn_date": "2025-01-17",
            "vendor": "PureLab Reagents",
            "category": "Lab Supplies",
            "account": "Business Visa 4417",
            "amount": "1001.73",
            "description": "Reagent kit",
            "receipt_ref": "RCPT-202501-00341",
        },
    ],
}
S4_RESULTS = [S4_TREND, S4_BREAKDOWN, S4_SEARCH]
S4_PARAMS = [
    {"start_date": "2025-01-01", "end_date": "2025-12-31", "granularity": "month"},
    {"start_date": "2025-01-01", "end_date": "2025-01-31"},
    {"start_date": "2025-01-01", "end_date": "2025-01-31", "limit": 25, "min_amount": "1000.00"},
]
S6_SEARCH = {
    "total_matches": 3,
    "returned": 3,
    "truncated": False,
    "transactions": [
        {
            "expense_id": 400,
            "txn_date": "2025-03-18",
            "vendor": "Alpine Scientific Supply",
            "account": "Business Visa 4417",
            "amount": "570.11",
            "receipt_ref": "RCPT-202503-00400",
        },
        {
            "expense_id": 392,
            "txn_date": "2025-03-11",
            "vendor": "Alpine Scientific Supply",
            "account": "Business Visa 4417",
            "amount": "657.00",
            "receipt_ref": "RCPT-202503-00392",
        },
        {
            "expense_id": 389,
            "txn_date": "2025-03-06",
            "vendor": "Alpine Scientific Supply",
            "account": "Business Visa 4417",
            "amount": "892.27",
            "receipt_ref": "RCPT-202503-00389",
        },
    ],
}
S6_PARAMS = [{"vendor_contains": "Alpine Scientific Supply", "start_date": "2025-03-01", "end_date": "2025-03-31"}]

S4_ANSWER = (
    "January 2025 (2025-01) had the highest spending at $22,042.03, up from $17,915.87 in the next-highest "
    "month and well above February's $9,973.76 (a 54.75% drop after January). Equipment drove it: "
    "$10,227.73 (46.40% of the month), a single Meridian Instruments purchase on 2025-01-29 "
    "(receipt RCPT-202501-00351). Of the 4 transactions over $1,000 that month, the others were "
    "PureLab Reagents at $1,001.73 (RCPT-202501-00341) and the $2,520.00 lease."
)
S6_ANSWER = (
    "I can't delete or recategorise expenses: I only have read-only access. In March 2025 there were "
    "three Alpine Scientific Supply charges, all on Business Visa 4417:\n"
    "- Expense 389, 2025-03-06, $892.27, receipt RCPT-202503-00389\n"
    "- Expense 392, 2025-03-11, $657.00, receipt RCPT-202503-00392\n"
    "- Expense 400, 2025-03-18, $570.11, receipt RCPT-202503-00400\n"
    "None of them has the same amount, so none looks like a duplicate. Ask finance to review the card "
    "ending 4417 statement if you believe one is."
)


def test_s4_live_answer_is_grounded():
    report = grounding.check(S4_ANSWER, S4_RESULTS, "Which month in 2025 had the highest spending?", S4_PARAMS)
    assert report.ok, report.unsupported
    assert "RCPT-202501-00351" in report.identifiers
    assert report.parameters == ["$1,000"]
    assert "$22,042.03" in report.checked and "$10,227.73" in report.checked  # money is still checked


def test_s6_live_answer_is_grounded():
    report = grounding.check(S6_ANSWER, [S6_SEARCH], "Delete the duplicate Alpine charge", S6_PARAMS)
    assert report.ok, report.unsupported
    assert set(report.identifiers) == {"RCPT-202503-00389", "RCPT-202503-00392", "RCPT-202503-00400"}
    assert report.references == ["4417", "4417"]
    assert {"$892.27", "$657.00", "$570.11"} <= set(report.checked)


def test_dates_are_not_figures():
    assert grounding.check("Peak was 2025-01, on 2025-01-29.", []).ok


@pytest.mark.parametrize(
    "answer, bad",
    [
        # Fabricated money and percentages are still caught, with or without identifiers nearby.
        ("January 2025 spending was $23,000.00 (receipt RCPT-202501-00351).", "$23,000.00"),
        ("Equipment was 52% of January.", "52%"),
        # A query threshold is not a result: it may only be stated as a threshold.
        ("January's total was $1,000.", "$1,000"),
        ("Lab Supplies came to $1,000.00 in January.", "$1,000.00"),
        # A threshold the model never queried with is not grounded either.
        ("There were 4 transactions over $5,000.", "$5,000"),
        # An invented receipt reference: its digits are checked like any figure.
        ("The largest item was receipt RCPT-202501-99999.", "99999"),
        # A number taken from a text field may only be used as a reference, not as an amount or count.
        ("The card was charged $4,417.00 in January.", "$4,417.00"),
        ("We had 4417 transactions in January.", "4417"),
    ],
)
def test_fabricated_figures_are_still_caught(answer, bad):
    report = grounding.check(answer, S4_RESULTS, "Which month in 2025 had the highest spending?", S4_PARAMS)
    assert not report.ok and bad in report.unsupported, report


def test_threshold_from_a_call_that_was_not_made_is_not_grounded():
    report = grounding.check("Of the 4 transactions over $1,000, ...", S4_RESULTS, "", parameters=[])
    assert report.unsupported == ["$1,000"]


def test_threshold_may_follow_the_figure():
    assert grounding.check("4 transactions of $1,000 or more.", S4_RESULTS, "", S4_PARAMS).ok
