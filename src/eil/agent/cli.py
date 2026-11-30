"""Command-line conversational BI.

    uv run eil-ask "What was our total spending in 2025?"
    uv run eil-ask --max-tool-calls 1 "Which month in 2025 had the highest spending, and why?"

Needs ANTHROPIC_API_KEY (or another Anthropic credential), plus EIL_READER_DSN and EIL_AUDIT_DSN.
Each run gets a run_id, which is stored with every MCP audit row it caused:

    make audit-run RUN_ID=run-...
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

import anyio

from eil.agent.bridge import McpToolbox, default_server_params
from eil.agent.llm import DEFAULT_MODEL, ClaudeLLM
from eil.agent.loop import Agent, Budget, new_run_id


async def _run(args: argparse.Namespace) -> int:
    budget = Budget(
        max_llm_calls=args.max_model_calls,
        max_tool_calls=args.max_tool_calls,
        max_total_tokens=args.max_tokens,
        max_seconds=args.max_seconds,
    )
    agent = Agent(
        ClaudeLLM(model=args.model, effort=args.effort),
        budget,
        trace_dir=Path(args.trace_dir) if args.trace_dir else None,
    )
    async with McpToolbox(default_server_params(), run_id=new_run_id()) as toolbox:
        result = await agent.ask(args.question, toolbox)
    print(json.dumps(asdict(result), indent=2, default=str) if args.json else result.render())
    return 0 if result.status in ("answered", "clarification_needed") else 2


def main() -> None:
    p = argparse.ArgumentParser(prog="eil-ask", description="Ask a question about expenses.")
    p.add_argument("question")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--max-tool-calls", type=int, default=Budget.max_tool_calls)
    p.add_argument("--max-model-calls", type=int, default=Budget.max_llm_calls)
    p.add_argument("--max-tokens", type=int, default=Budget.max_total_tokens, help="input+output, whole run")
    p.add_argument("--max-seconds", type=float, default=Budget.max_seconds)
    p.add_argument("--trace-dir", default="runs", help="where to write the full run trace ('' to disable)")
    p.add_argument("--json", action="store_true")
    raise SystemExit(anyio.run(_run, p.parse_args()))


if __name__ == "__main__":
    main()
