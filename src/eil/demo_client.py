"""Demonstrate the MCP server with a real MCP client over stdio.

Launches `python -m eil.server` as a subprocess (exactly as Claude Desktop or Claude Code
would), performs the protocol handshake, lists the tools, calls each one, and shows that an
invalid request is rejected. No LLM is involved: this proves the server contract on its own.

    uv run eil-demo                 # needs EIL_READER_DSN and EIL_AUDIT_DSN in the environment
"""

from __future__ import annotations

import json
import os
import sys

import anyio
from mcp import Client
from mcp.client.stdio import StdioServerParameters

CALLS: list[tuple[str, dict]] = [
    ("expense_summary", {"start_date": "2025-01-01", "end_date": "2025-12-31"}),
    ("category_breakdown", {"start_date": "2025-01-01", "end_date": "2025-12-31"}),
    ("spending_trend", {"start_date": "2025-01-01", "end_date": "2025-12-31", "granularity": "quarter"}),
    (
        "search_transactions",
        {"start_date": "2025-10-01", "end_date": "2025-12-31", "missing_receipt_only": True, "limit": 5},
    ),
    # Deliberately invalid: the server must refuse and audit it.
    ("search_transactions", {"limit": 5000}),
    ("expense_summary", {"start_date": "2025-01-01", "end_date": "2025-12-31", "category": "Snacks"}),
]


def server_params() -> StdioServerParameters:
    env = {k: v for k, v in os.environ.items() if k.startswith("EIL_") and k.endswith("_DSN")}
    env.pop("EIL_ADMIN_DSN", None)  # the server never gets admin credentials
    env.pop("EIL_TEST_ADMIN_DSN", None)
    env["PATH"] = os.environ.get("PATH", "")
    return StdioServerParameters(command=sys.executable, args=["-m", "eil.server"], env=env)


def _print(title: str, body: object) -> None:
    print(f"\n=== {title}")
    print(body if isinstance(body, str) else json.dumps(body, indent=2)[:2500])


async def run() -> None:
    async with Client(server_params()) as client:
        tools = await client.list_tools()
        _print(
            "tools/list",
            [
                {"name": t.name, "read_only": bool(t.annotations and t.annotations.read_only_hint)}
                for t in tools.tools
            ],
        )
        for name, args in CALLS:
            result = await client.call_tool(name, args)
            label = f"tools/call {name} {json.dumps(args)}"
            if result.is_error:
                _print(label + "  -> REFUSED", result.content[0].text)
            else:
                _print(label, result.structured_content)


def main() -> None:
    anyio.run(run)


if __name__ == "__main__":
    main()
