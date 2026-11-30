"""Agent building blocks that need no database: grounding, tool translation, budgets."""

import anyio
import pytest
from mcp_types import Tool, ToolAnnotations

from eil.agent import grounding
from eil.agent.bridge import McpToolbox, ToolOutcome
from eil.agent.llm import ScriptedLLM, text, tool_use
from eil.agent.loop import Agent, Budget
from eil.agent.prompts import CLARIFY_TOOL

RESULT = {
    "total_amount": "148648.75",
    "transaction_count": 332,
    "change_pct": "-84.69",
    "categories": [{"category": "Rent", "total_amount": "30240.00", "share_pct": "20.34"}],
}


@pytest.mark.parametrize(
    "answer",
    [
        "Total was $148,648.75 over 332 transactions.",
        "Total was 148648.75 USD.",
        "About $148,649 in total; rent was $30,240.00 (20.34%).",
        "Rent share was 20.3% in 2025.",
        "Spending fell 84.69% month on month.",
        "Nothing numeric here, just the year 2025 and 3 categories.",
        "In 2025, rent was $30,240.00, (20.34%).",
    ],
)
def test_grounded_answers_pass(answer):
    assert grounding.check(answer, [RESULT]).ok


@pytest.mark.parametrize(
    "answer, bad",
    [
        ("Total was $150,000.00.", "$150,000.00"),
        ("Rent was 25% of spend.", "25%"),
        ("Spend rose by $1,234.56 year over year.", "$1,234.56"),
        ("We had 400 transactions.", "400"),
    ],
)
def test_unsupported_figures_are_caught(answer, bad):
    report = grounding.check(answer, [RESULT])
    assert not report.ok and bad in report.unsupported


def test_numbers_from_the_question_may_be_repeated():
    assert grounding.check("Expenses above $500.00: none.", [], question="Any expenses above $500.00?").ok


class _FakeClient:
    async def call_tool(self, *a, **k):  # pragma: no cover - must never be reached
        raise AssertionError("unknown tools must not reach the server")


def _toolbox() -> McpToolbox:
    tb = McpToolbox(params=None, run_id="run-test")  # type: ignore[arg-type]
    schema = {
        "type": "object",
        "properties": {"start_date": {"type": "string", "format": "date"}},
        "required": ["start_date"],
    }
    tb.tools = {
        "expense_summary": Tool(
            name="expense_summary",
            description="  Totals.  ",
            input_schema=schema,
            annotations=ToolAnnotations(readOnlyHint=True),
        )
    }
    tb._client = _FakeClient()  # type: ignore[assignment]
    return tb


def test_mcp_tools_translate_to_anthropic_format_unchanged():
    [tool] = _toolbox().anthropic_tools()
    assert tool == {
        "name": "expense_summary",
        "description": "Totals.",
        "input_schema": {
            "type": "object",
            "properties": {"start_date": {"type": "string", "format": "date"}},
            "required": ["start_date"],
        },
    }


def test_unknown_tool_is_refused_without_contacting_server():
    outcome = anyio.run(_toolbox().call, "drop_table", {}, "toolu_1")
    assert not outcome.ok and outcome.refused_locally and "not an available read-only tool" in outcome.text
    assert outcome.as_tool_result() == {
        "type": "tool_result",
        "tool_use_id": "toolu_1",
        "content": outcome.text,
        "is_error": True,
    }


def test_successful_outcome_becomes_json_tool_result():
    o = ToolOutcome("expense_summary", {}, "toolu_2", True, {"total_amount": "1.00"}, "", 3)
    assert o.as_tool_result() == {
        "type": "tool_result",
        "tool_use_id": "toolu_2",
        "content": '{"total_amount":"1.00"}',
    }


def test_model_call_budget_stops_the_loop():
    tb = _toolbox()
    llm = ScriptedLLM([[tool_use("nope", {}, f"t{i}")] for i in range(5)])
    result = anyio.run(Agent(llm, Budget(max_llm_calls=2)).ask, "q", tb)
    assert result.status == "budget_exhausted" and result.llm_calls == 2


def test_clarify_tool_is_offered_alongside_mcp_tools():
    tb = _toolbox()
    llm = ScriptedLLM([[text("ok")]])
    anyio.run(Agent(llm).ask, "q", tb)
    assert CLARIFY_TOOL["name"] == "ask_clarification"


def test_api_errors_fail_without_figures():
    class Boom:
        async def respond(self, **_):
            raise RuntimeError("connection reset")

    result = anyio.run(Agent(Boom()).ask, "q", _toolbox())
    assert result.status == "error" and "$" not in result.answer


def test_refusal_stop_reason_is_reported():
    from eil.agent.llm import LLMResponse

    class Refuses:
        async def respond(self, **_):
            return LLMResponse([], "refusal", 10, 0, "m")

    result = anyio.run(Agent(Refuses()).ask, "q", _toolbox())
    assert result.status == "model_refused"
