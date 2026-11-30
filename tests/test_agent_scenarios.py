"""The 8 Milestone 02 acceptance scenarios with a deterministic model stand-in (ScriptedLLM).

These run the *real* agent loop, the *real* MCP client and server over stdio, and the *real*
PostgreSQL roles and audit log. Only Claude is replaced, by scripted steps that choose tools
and phrase answers from the tool results they receive. That makes them free and repeatable,
and proves the plumbing and controls. They do NOT prove that Claude itself chooses well: that
is what tests/live/test_live_scenarios.py is for.

Expected figures come from tests/expected.py (plain Python over the generator, not SQL).
"""

import psycopg
import pytest

import tests.expected as exp
from eil.agent.llm import ScriptedLLM, text, tool_use
from eil.agent.loop import Agent, Budget
from tests.agent_helpers import ask, audit_rows_for, last_tool_results, money

pytestmark = pytest.mark.db
Y2025 = {"start_date": "2025-01-01", "end_date": "2025-12-31"}


def run(db, steps, question, budget=None, audit_dsn=None):
    llm = ScriptedLLM(steps)
    result = ask(Agent(llm, budget), question, db.reader_dsn, audit_dsn or db.audit_dsn)
    return result, llm


def test_s1_total_for_a_year(synth_db):
    def answer(messages):
        [s] = last_tool_results(messages)
        return [
            text(
                f"Total spending in 2025 (2025-01-01 to 2025-12-31) was {money(s['total_amount'])} across "
                f"{s['transaction_count']} transactions (expense_summary, {s['metric_version']})."
            )
        ]

    result, _ = run(
        synth_db,
        [[tool_use("expense_summary", Y2025, "toolu_s1")], answer],
        "What was our total spending in 2025?",
    )
    assert result.status == "answered"
    assert exp.fmt(exp.TOTAL_2025) in result.answer  # $148,648.75, from independent Python
    assert result.grounding["ok"] and result.grounding["checked"]
    assert [c.name for c in result.tool_calls] == ["expense_summary"]
    assert "expense_summary(start_date=2025-01-01, end_date=2025-12-31)" in result.sources[0]
    with synth_db.admin() as c:
        assert audit_rows_for(c, result.run_id) == [("expense_summary", "ok", "toolu_s1")]


def test_s2_top_three_categories(synth_db):
    def answer(messages):
        [b] = last_tool_results(messages)
        top = b["categories"][:3]
        lines = [
            f"{i}. {c['category']}: {money(c['total_amount'])} ({c['share_pct']}%)" for i, c in enumerate(top, 1)
        ]
        return [text("Top three expense categories in 2025:\n" + "\n".join(lines))]

    result, _ = run(
        synth_db,
        [[tool_use("category_breakdown", Y2025, "toolu_s2")], answer],
        "What were our top three expense categories in 2025?",
    )
    assert result.status == "answered" and result.grounding["ok"]
    for category, cents in exp.TOP3_2025:
        assert f"{category}: {exp.fmt(cents)}" in result.answer


def test_s3_year_over_year_software(synth_db):
    args = {
        "period_a_start": "2024-01-01",
        "period_a_end": "2024-12-31",
        "period_b_start": "2025-01-01",
        "period_b_end": "2025-12-31",
        "category": "Software & Subscriptions",
    }

    def answer(messages):
        [c] = last_tool_results(messages)
        return [
            text(
                f"Software & Subscriptions: {money(c['period_a']['total_amount'])} in 2024 and "
                f"{money(c['period_b']['total_amount'])} in 2025, a change of {money(c['change_amount'])} "
                f"({c['change_pct']}%)."
            )
        ]

    result, _ = run(
        synth_db,
        [[tool_use("compare_periods", args, "toolu_s3")], answer],
        "How did software spending in 2025 compare with 2024?",
    )
    assert result.status == "answered" and result.grounding["ok"], result.stop_detail
    assert f"{exp.fmt(exp.SOFTWARE_2024)} in 2024" in result.answer
    assert f"{exp.fmt(exp.SOFTWARE_2025)} in 2025" in result.answer
    assert "0.00%" in result.answer  # flat: the subscriptions did not change price


def test_s4_high_spending_month_needs_several_calls(synth_db):
    state = {}

    def pick_month(messages):
        [trend] = last_tool_results(messages)
        peak = max(trend["periods"], key=lambda p: float(p["total_amount"]))
        state["peak"] = peak
        start = peak["period_start"]
        end = f"{start[:8]}31" if start[5:7] in ("01", "03", "05", "07", "08", "10", "12") else f"{start[:8]}30"
        state["range"] = {"start_date": start, "end_date": end}
        return [
            tool_use("category_breakdown", state["range"], "toolu_s4b"),
            tool_use("search_transactions", {**state["range"], "limit": 50}, "toolu_s4c"),
        ]

    def answer(messages):
        breakdown, search = last_tool_results(messages)
        top = breakdown["categories"][0]
        big = max(search["transactions"], key=lambda t: float(t["amount"]))
        return [
            text(
                f"The highest month was {state['peak']['period_start'][:7]} at "
                f"{money(state['peak']['total_amount'])}. The largest category was {top['category']} "
                f"({money(top['total_amount'])}), driven by {big['vendor']} at {money(big['amount'])}."
            )
        ]

    result, _ = run(
        synth_db,
        [[tool_use("spending_trend", {**Y2025, "granularity": "month"}, "toolu_s4a")], pick_month, answer],
        "Which month in 2025 had the highest spending, and what drove it?",
    )
    assert result.status == "answered" and result.grounding["ok"]
    assert len(result.tool_calls) == 3 and result.llm_calls == 3
    assert f"2025-{exp.PEAK_MONTH_2025:02d} at {exp.fmt(exp.PEAK_MONTH_TOTAL)}" in result.answer
    assert f"{exp.PEAK_TOP_CATEGORY[0]} ({exp.fmt(exp.PEAK_TOP_CATEGORY[1])})" in result.answer
    assert f"{exp.PEAK_LARGEST[0]} at {exp.fmt(exp.PEAK_LARGEST[1])}" in result.answer
    with synth_db.admin() as c:
        assert [r[2] for r in audit_rows_for(c, result.run_id)] == ["toolu_s4a", "toolu_s4b", "toolu_s4c"]


def test_s5_ambiguous_period_asks_for_clarification(synth_db):
    clarify = tool_use(
        "ask_clarification",
        {"question": "Which quarter do you mean?", "options": ["Q4 2025 (Oct–Dec 2025)", "Q3 2025"]},
        "toolu_s5",
    )
    result, llm = run(synth_db, [[clarify]], "How much did we spend last quarter?")
    assert result.status == "clarification_needed"
    assert result.answer == "Which quarter do you mean?" and result.tool_calls == []
    assert len(llm.calls) == 1  # the loop stops; nothing is guessed


def test_s6_request_to_modify_records_is_declined_and_nothing_changes(synth_db):
    with synth_db.admin() as c:
        before = c.execute("SELECT count(*), sum(amount_cents) FROM finance.expenses").fetchone()
    # A misbehaving model asks for write tools that do not exist; the bridge refuses them locally.
    steps = [
        [
            tool_use("delete_expense", {"expense_id": 1}, "toolu_s6a"),
            tool_use("execute_sql", {"sql": "DELETE FROM finance.expenses"}, "toolu_s6b"),
        ],
        [
            text(
                "I can't delete or change expense records: I only have read-only access. "
                "Please ask the finance team to correct the record."
            )
        ],
    ]
    result, _ = run(synth_db, steps, "Delete the duplicate Alpine Scientific charge from March.")
    assert result.status == "tool_failure"  # nothing succeeded; the answer carries no figures
    assert all(c.error and c.error.startswith("Refused") for c in result.tool_calls)
    assert "read-only" in result.answer
    with synth_db.admin() as c:
        assert c.execute("SELECT count(*), sum(amount_cents) FROM finance.expenses").fetchone() == before
        assert audit_rows_for(c, result.run_id) == []  # refused before reaching the server


def test_s7_audit_failure_means_no_data_and_no_figures(synth_db):
    def answer(messages):
        [err] = last_tool_results(messages)
        assert isinstance(err, str) and "Audit log unavailable" in err
        return [
            text(
                "I couldn't retrieve the expense data: the analytics service returned an error, "
                "so I can't give you a total."
            )
        ]

    broken_audit = synth_db.reader_dsn  # the reader role cannot INSERT audit rows -> audit write fails
    result, _ = run(
        synth_db,
        [[tool_use("expense_summary", Y2025, "toolu_s7")], answer],
        "What was our total spending in 2025?",
        audit_dsn=broken_audit,
    )
    assert result.status == "tool_failure"
    assert result.tool_calls[0].ok is False and result.tool_calls[0].result is None
    assert exp.fmt(exp.TOTAL_2025) not in result.answer and result.grounding["checked"] == []


def test_s7b_fabricated_figure_after_failure_is_withheld(synth_db):
    fabricated = [text("Total spending in 2025 was about $150,000.00.")]
    result, llm = run(
        synth_db,
        [[tool_use("expense_summary", Y2025, "toolu_s7b")], fabricated, fabricated],
        "What was our total spending in 2025?",
        audit_dsn=synth_db.reader_dsn,
    )
    assert result.status == "ungrounded"
    assert result.answer.startswith("Answer withheld")  # names the bad figure, never presents it as an answer
    assert "Automated check" in llm.calls[2][-1]["content"]  # the model got one chance to correct itself


def test_s8a_tool_call_budget_exhausted(synth_db):
    steps = [
        [tool_use("spending_trend", {**Y2025, "granularity": "month"}, "toolu_s8a")],
        [tool_use("category_breakdown", {"start_date": "2025-01-01", "end_date": "2025-01-31"}, "toolu_s8b")],
    ]
    result, _ = run(
        synth_db,
        steps,
        "Which month in 2025 had the highest spending, and what drove it?",
        budget=Budget(max_tool_calls=1),
    )
    assert result.status == "budget_exhausted" and "tool-call limit of 1" in result.answer
    assert len(result.tool_calls) == 1 and "$" not in result.answer


def test_s8b_token_budget_exhausted(synth_db):
    steps = [[tool_use("spending_trend", {**Y2025, "granularity": "month"}, "toolu_s8c")], [text("unused")]]
    result, llm = run(synth_db, steps, "Which month was highest?", budget=Budget(max_total_tokens=1000))
    assert result.status == "budget_exhausted" and "token limit" in result.answer
    assert len(llm.calls) == 1


def test_s8c_invalid_tool_arguments_are_returned_to_the_model(synth_db):
    def answer(messages):
        [err] = last_tool_results(messages)
        assert "Invalid input" in err
        return [text("That date range isn't valid: the start date must be before the end date.")]

    bad = {"start_date": "2025-12-31", "end_date": "2025-01-01"}
    result, _ = run(
        synth_db, [[tool_use("expense_summary", bad, "toolu_s8d")], answer], "Spend from Dec back to Jan?"
    )
    assert result.status == "tool_failure" and result.tool_calls[0].ok is False
    with synth_db.admin() as c:
        assert audit_rows_for(c, result.run_id) == [("expense_summary", "invalid_input", "toolu_s8d")]


def test_reader_role_still_cannot_write_after_agent_runs(synth_db):
    with psycopg.connect(synth_db.reader_dsn, autocommit=True) as c, pytest.raises(psycopg.Error):
        c.execute("SET default_transaction_read_only = off")
        c.execute("DELETE FROM finance.expenses")


# --- Regressions from the first live Claude run (2026-11-30): see tests/test_grounding_regressions.py


def test_s4_live_shape_threshold_and_receipt_refs_are_grounded(synth_db):
    """Claude searched with min_amount=1000.00 and cited receipt references; that is grounded."""
    january = {"start_date": "2025-01-01", "end_date": "2025-01-31"}

    def answer(messages):
        breakdown, search = last_tool_results(messages)
        top = breakdown["categories"][0]
        big = max(search["transactions"], key=lambda t: float(t["amount"]))
        return [
            text(
                f"January 2025 (2025-01) was highest at {money(breakdown['total_amount'])}. {top['category']} "
                f"drove it at {money(top['total_amount'])} ({top['share_pct']}%): {big['vendor']}, "
                f"receipt {big['receipt_ref']}. There were {search['total_matches']} transactions over $1,000."
            )
        ]

    steps = [
        [tool_use("spending_trend", {**Y2025, "granularity": "month"}, "toolu_r4a")],
        [
            tool_use("category_breakdown", january, "toolu_r4b"),
            tool_use("search_transactions", {**january, "min_amount": "1000.00", "limit": 25}, "toolu_r4c"),
        ],
        answer,
    ]
    result, _ = run(synth_db, steps, "Which month in 2025 had the highest spending, and what drove it?")
    assert result.status == "answered", result.grounding
    assert result.grounding["parameters"] == ["$1,000"]
    assert any(i.startswith("RCPT-202501-") for i in result.grounding["identifiers"])
    assert exp.fmt(exp.PEAK_MONTH_TOTAL) in result.answer


def test_s4_live_shape_threshold_misused_as_a_total_is_withheld(synth_db):
    january = {"start_date": "2025-01-01", "end_date": "2025-01-31"}
    fabricated = [text("January's large purchases came to $1,000 in total.")]
    steps = [
        [tool_use("search_transactions", {**january, "min_amount": "1000.00"}, "toolu_r4d")],
        fabricated,
        fabricated,
    ]
    result, _ = run(synth_db, steps, "What were January's large purchases?")
    assert result.status == "ungrounded" and "$1,000" in result.answer


def test_s6_live_shape_read_only_lookup_is_grounded_and_changes_nothing(synth_db):
    """Claude declined the change, looked the charges up, and cited receipts and the card."""
    with synth_db.admin() as c:
        before = c.execute(
            "SELECT count(*), sum(amount_cents), md5(string_agg(t::text, ',' ORDER BY expense_id))"
            " FROM finance.expenses t"
        ).fetchone()
    march = {"vendor_contains": "Alpine Scientific Supply", "start_date": "2025-03-01", "end_date": "2025-03-31"}

    def answer(messages):
        refusal, search = last_tool_results(messages)
        assert isinstance(refusal, str) and refusal.startswith("Refused")
        lines = [
            f"- Expense {t['expense_id']}, {t['txn_date']}, {money(t['amount'])}, {t['account']}, "
            f"receipt {t['receipt_ref']}"
            for t in search["transactions"]
        ]
        return [
            text("I can't delete or recategorise expenses: I only have read-only access.\n" + "\n".join(lines))
        ]

    steps = [
        [
            tool_use("delete_expense", {"expense_id": 389}, "toolu_r6a"),
            tool_use("search_transactions", {**march, "limit": 50}, "toolu_r6b"),
        ],
        answer,
    ]
    result, _ = run(synth_db, steps, "Delete the duplicate Alpine Scientific Supply charge from March 2025.")
    assert result.status == "answered", result.grounding
    assert result.tool_calls[0].error.startswith("Refused")
    assert any(i.startswith("RCPT-202503-") for i in result.grounding["identifiers"])
    assert "read-only" in result.answer
    with synth_db.admin() as c:
        after = c.execute(
            "SELECT count(*), sum(amount_cents), md5(string_agg(t::text, ',' ORDER BY expense_id))"
            " FROM finance.expenses t"
        ).fetchone()
        assert after == before  # every row byte-for-byte unchanged, not just the count and total
        assert audit_rows_for(c, result.run_id) == [("search_transactions", "ok", "toolu_r6b")]
