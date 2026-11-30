"""The agent loop: question -> Claude chooses tools -> MCP executes governed SQL -> grounded answer.

Who decides what:
- Claude decides which tools to call, with what arguments, and how to phrase the answer.
- Code decides everything else: which tools exist (MCP discovery, read-only only), budgets,
  executing tool calls, whether an answer's figures are supported by tool results, and the
  "Sources" section, which is generated from the actual calls rather than written by the model.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from eil.agent import grounding
from eil.agent.bridge import McpToolbox
from eil.agent.llm import LLM
from eil.agent.prompts import CLARIFY_TOOL, PROMPT_VERSION, SYSTEM_PROMPT
from eil.redact import redact

Status = Literal[
    "answered",  # final answer, every figure grounded
    "clarification_needed",  # model asked the user a question instead of guessing
    "tool_failure",  # tools were attempted and none succeeded; answer contains no figures
    "budget_exhausted",  # a limit stopped the run before an answer
    "ungrounded",  # the model's answer contained unsupported figures twice; withheld
    "model_refused",  # the API returned stop_reason "refusal"
    "error",  # anything else (e.g. truncated output)
]

CORRECTION = (
    "Automated check: your answer contains figures that do not appear in any tool result: {}. "
    "Rewrite the answer using only figures exactly as returned by the tools, "
    "or call a tool that returns the figure you need."
)
WITHHELD = "Answer withheld: it contained figures that do not appear in any tool result ({figures})."


@dataclass
class Budget:
    max_llm_calls: int = 8
    max_tool_calls: int = 8
    max_total_tokens: int = 150_000  # input + output across the run
    max_seconds: float = 180.0


@dataclass
class ToolCallRecord:
    client_call_id: str
    name: str
    arguments: dict
    ok: bool
    duration_ms: int
    error: str | None
    result: dict | None


@dataclass
class AgentResult:
    run_id: str
    question: str
    status: Status
    answer: str
    sources: list[str] = field(default_factory=list)
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    clarification: dict | None = None
    grounding: dict | None = None
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    elapsed_s: float = 0.0
    model: str = ""
    prompt_version: str = PROMPT_VERSION
    stop_detail: str | None = None

    @property
    def successful_results(self) -> list[dict]:
        return [c.result for c in self.tool_calls if c.ok and c.result is not None]

    def render(self) -> str:
        lines = [self.answer.strip()]
        if self.clarification and self.clarification.get("options"):
            lines += ["", "Options: " + "; ".join(self.clarification["options"])]
        if self.sources:
            lines += ["", "Sources (generated from the tool calls, not by the model):", *self.sources]
        lines += [
            "",
            f"[status: {self.status} · run_id: {self.run_id} · tool calls: {len(self.tool_calls)} · "
            f"model calls: {self.llm_calls} · tokens: {self.input_tokens} in / {self.output_tokens} out · "
            f"{self.elapsed_s:.1f}s]",
        ]
        return "\n".join(lines)


def describe_source(call: ToolCallRecord, run_id: str) -> str:
    args = ", ".join(f"{k}={v}" for k, v in call.arguments.items() if v not in (None, False))
    version = (call.result or {}).get("metric_version", "?")
    return f"- {call.name}({args}) · {version} · audit run_id={run_id}, client_call_id={call.client_call_id}"


def _text_of(content: list[dict]) -> str:
    return "\n".join(b.get("text", "") for b in content if b.get("type") == "text").strip()


class Agent:
    def __init__(self, llm: LLM, budget: Budget | None = None, trace_dir: Path | None = None):
        self.llm = llm
        self.budget = budget or Budget()
        self.trace_dir = trace_dir

    async def ask(self, question: str, toolbox: McpToolbox) -> AgentResult:
        started = time.monotonic()
        result = AgentResult(run_id=toolbox.run_id, question=question, status="error", answer="")
        tools = [*toolbox.anthropic_tools(), CLARIFY_TOOL]
        messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
        corrected = False

        def stop(status: Status, answer: str, detail: str | None = None) -> AgentResult:
            result.status, result.answer, result.stop_detail = status, answer, detail
            return result

        def over_budget() -> str | None:
            b = self.budget
            if result.llm_calls >= b.max_llm_calls:
                return f"model-call limit of {b.max_llm_calls} reached"
            if result.input_tokens + result.output_tokens >= b.max_total_tokens:
                return f"token limit of {b.max_total_tokens} reached"
            if time.monotonic() - started >= b.max_seconds:
                return f"time limit of {b.max_seconds:.0f}s reached"
            return None

        def exhausted(reason: str) -> AgentResult:
            return stop(
                "budget_exhausted",
                f"Stopped before answering: {reason}. No figures are reported because the analysis "
                "was incomplete. Try a narrower question.",
                reason,
            )

        try:
            while True:
                if reason := over_budget():
                    exhausted(reason)
                    break
                resp = await self.llm.respond(system=SYSTEM_PROMPT, messages=messages, tools=tools)
                result.llm_calls += 1
                result.input_tokens += resp.input_tokens
                result.output_tokens += resp.output_tokens
                result.model = resp.model
                messages.append({"role": "assistant", "content": resp.content})

                if resp.stop_reason == "refusal":
                    stop("model_refused", "The model declined to answer this request.", "refusal")
                    break
                if resp.stop_reason == "max_tokens":
                    stop("error", "The answer was cut off (max_tokens). No partial figures are reported.")
                    break

                tool_uses = [b for b in resp.content if b.get("type") == "tool_use"]
                if not tool_uses:
                    answer = _text_of(resp.content)
                    report = grounding.check(
                        answer,
                        result.successful_results,
                        question,
                        [c.arguments for c in result.tool_calls if c.ok],
                    )
                    result.grounding = asdict(report)
                    if not report.ok and not corrected:
                        corrected = True
                        messages.append(
                            {"role": "user", "content": CORRECTION.format(", ".join(report.unsupported))}
                        )
                        continue
                    if not report.ok:
                        stop("ungrounded", WITHHELD.format(figures=", ".join(report.unsupported)))
                        break
                    failed_only = result.tool_calls and not result.successful_results
                    stop("tool_failure" if failed_only else "answered", answer)
                    break

                clarify = next((b for b in tool_uses if b["name"] == CLARIFY_TOOL["name"]), None)
                if clarify is not None:
                    result.clarification = clarify.get("input", {})
                    stop("clarification_needed", str(result.clarification.get("question", "")).strip())
                    break

                tool_results = []
                for block in tool_uses:
                    if len(result.tool_calls) >= self.budget.max_tool_calls:
                        break
                    outcome = await toolbox.call(block["name"], dict(block.get("input") or {}), block["id"])
                    result.tool_calls.append(
                        ToolCallRecord(
                            outcome.client_call_id,
                            outcome.name,
                            outcome.arguments,
                            outcome.ok,
                            outcome.duration_ms,
                            None if outcome.ok else redact(outcome.text),
                            outcome.structured,
                        )
                    )
                    tool_results.append(outcome.as_tool_result())
                if len(tool_results) < len(tool_uses):
                    exhausted(f"tool-call limit of {self.budget.max_tool_calls} reached")
                    break
                messages.append({"role": "user", "content": tool_results})
        except Exception as exc:  # API errors, transport failures: fail without figures
            failed = f"The request failed ({type(exc).__name__}). No figures are reported."
            stop("error", failed, redact(str(exc))[:300])

        result.sources = [describe_source(c, result.run_id) for c in result.tool_calls if c.ok]
        result.elapsed_s = time.monotonic() - started
        if self.trace_dir is not None:
            self._write_trace(result, messages)
        return result

    def _write_trace(self, result: AgentResult, messages: list[dict]) -> None:
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        path = self.trace_dir / f"{result.run_id}.json"
        trace = json.dumps({"result": asdict(result), "messages": messages}, indent=2, default=str)
        path.write_text(redact(trace))


def new_run_id() -> str:
    return f"run-{uuid.uuid4().hex[:16]}"
