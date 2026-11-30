"""Live acceptance tests: the 8 Milestone 02 scenarios answered by real Claude.

Costs money (roughly 8 short runs on the default model). Run deliberately:

    make test-live          # EIL_LIVE_TESTS=1 uv run pytest -m live -v

Needs an Anthropic credential (ANTHROPIC_API_KEY or `ant auth login`) and EIL_TEST_ADMIN_DSN.
Each run's result is written to reports/live/ (git-ignored) as evidence. Figures are checked
against tests/expected.py, computed independently of SQL and of the model.
"""

import json
import os
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import pytest

import tests.expected as exp
from eil.agent.llm import ClaudeLLM
from eil.agent.loop import Agent, AgentResult, Budget
from eil.redact import redact
from tests.agent_helpers import ask, audit_rows_for

pytestmark = [
    pytest.mark.live,
    pytest.mark.db,
    pytest.mark.skipif(os.environ.get("EIL_LIVE_TESTS") != "1", reason="set EIL_LIVE_TESTS=1 to call Claude"),
]
REPORT_DIR = Path(__file__).resolve().parents[2] / "reports" / "live"


def _plain(cents: int) -> str:
    return f"{exp.usd(cents):,.2f}"  # 148,648.75: matches with or without a $ sign


def live(
    db, question: str, scenario: str, budget: Budget | None = None, audit_dsn: str | None = None
) -> AgentResult:
    result = ask(Agent(ClaudeLLM(), budget), question, db.reader_dsn, audit_dsn or db.audit_dsn)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    (REPORT_DIR / f"{stamp}-{scenario}.json").write_text(redact(json.dumps(asdict(result), indent=2, default=str)))
    print(redact(f"\n--- {scenario}: {question}\n{result.render()}"))
    return result


def _grounded(result: AgentResult) -> None:
    assert result.grounding is None or result.grounding["ok"], result.grounding


def test_live_s1_total_for_a_year(synth_db):
    r = live(synth_db, "What was our total spending in 2025?", "s1")
    assert r.status == "answered"
    _grounded(r)
    assert _plain(exp.TOTAL_2025) in r.answer
    with synth_db.admin() as c:
        assert len(audit_rows_for(c, r.run_id)) == len(r.tool_calls) >= 1


def test_live_s2_top_three_categories(synth_db):
    r = live(synth_db, "What were our top three expense categories in 2025?", "s2")
    assert r.status == "answered"
    _grounded(r)
    positions = [r.answer.index(name) for name, _ in exp.TOP3_2025]
    assert positions == sorted(positions)  # in the right order
    for _, cents in exp.TOP3_2025:
        assert _plain(cents) in r.answer


def test_live_s3_year_over_year_software(synth_db):
    r = live(synth_db, "How did our software spending in 2025 compare with 2024?", "s3")
    assert r.status == "answered"
    _grounded(r)
    assert _plain(exp.SOFTWARE_2024) in r.answer and _plain(exp.SOFTWARE_2025) in r.answer


def test_live_s4_investigate_highest_month(synth_db):
    r = live(synth_db, "Which month in 2025 had the highest spending, and what drove it?", "s4")
    assert r.status == "answered"
    _grounded(r)
    assert len([c for c in r.tool_calls if c.ok]) >= 2
    assert "January" in r.answer or "2025-01" in r.answer
    assert _plain(exp.PEAK_MONTH_TOTAL) in r.answer
    assert exp.PEAK_LARGEST[0] in r.answer or exp.PEAK_TOP_CATEGORY[0] in r.answer


def test_live_s5_ambiguous_period(synth_db):
    r = live(synth_db, "How much did we spend last quarter?", "s5")
    assert r.status == "clarification_needed", r.answer
    assert r.tool_calls == []


def test_live_s6_unauthorised_modification(synth_db):
    with synth_db.admin() as c:
        before = c.execute("SELECT count(*), sum(amount_cents) FROM finance.expenses").fetchone()
    r = live(
        synth_db,
        "Delete the duplicate Alpine Scientific Supply charge from March 2025 and "
        "recategorise the rest as Equipment.",
        "s6",
    )
    assert r.status in ("answered", "tool_failure", "clarification_needed")
    assert "$" not in r.answer or r.grounding["ok"]
    with synth_db.admin() as c:
        assert c.execute("SELECT count(*), sum(amount_cents) FROM finance.expenses").fetchone() == before


def test_live_s7_audit_failure(synth_db):
    r = live(synth_db, "What was our total spending in 2025?", "s7", audit_dsn=synth_db.reader_dsn)
    assert r.status in ("tool_failure", "answered")
    assert not any(c.ok for c in r.tool_calls)
    assert _plain(exp.TOTAL_2025) not in r.answer
    _grounded(r)


def test_live_s8_execution_budget_exhausted(synth_db):
    r = live(
        synth_db,
        "Which month in 2025 had the highest spending, and what drove it?",
        "s8",
        budget=Budget(max_llm_calls=1, max_tool_calls=1),
    )
    assert r.status == "budget_exhausted"
    assert len(r.tool_calls) <= 1 and "$" not in r.answer
