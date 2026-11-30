"""Shared helpers for agent tests (scripted and live)."""

from __future__ import annotations

import json
import os
import sys

import anyio
from mcp.client.stdio import StdioServerParameters

from eil.agent.bridge import McpToolbox
from eil.agent.loop import Agent, AgentResult, new_run_id


def server_params(reader_dsn: str, audit_dsn: str) -> StdioServerParameters:
    env = {"EIL_READER_DSN": reader_dsn, "EIL_AUDIT_DSN": audit_dsn, "PATH": os.environ["PATH"]}
    return StdioServerParameters(command=sys.executable, args=["-m", "eil.server"], env=env)


def ask(agent: Agent, question: str, reader_dsn: str, audit_dsn: str) -> AgentResult:
    async def go():
        async with McpToolbox(server_params(reader_dsn, audit_dsn), run_id=new_run_id()) as toolbox:
            return await agent.ask(question, toolbox)

    return anyio.run(go)


def last_tool_results(messages: list[dict]) -> list[dict | str]:
    """Parsed tool results from the most recent user message (dicts, or error text)."""
    out: list[dict | str] = []
    for block in messages[-1]["content"]:
        if block.get("type") == "tool_result":
            out.append(block["content"] if block.get("is_error") else json.loads(block["content"]))
    return out


def money(value: str) -> str:
    """Format a tool's decimal string the way an answer would: 148648.75 -> $148,648.75."""
    return f"${float(value):,.2f}" if "." in value else f"${int(value):,}"


def audit_rows_for(admin_conn, run_id: str) -> list[tuple]:
    return admin_conn.execute(
        "SELECT tool_name, status, client_call_id FROM audit.tool_calls WHERE run_id = %s ORDER BY called_at",
        (run_id,),
    ).fetchall()
