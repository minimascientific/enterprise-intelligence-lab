"""The MCP side of the agent: discover tools from the server and execute the model's requests.

MCP and native LLM tool calling meet here:
- `tools/list` from the MCP server gives each tool's name, description and JSON Schema.
- `anthropic_tools()` re-expresses them in the Messages API `tools` format, unchanged.
- When Claude returns a `tool_use` block, `call()` sends `tools/call` through a real MCP client,
  attaching the agent run id and Claude's tool_use id in the request `_meta`, so every row in
  audit.tool_calls can be joined back to the conversation that caused it.

Only tools the server marks read-only are offered to the model. Anything else the model asks
for is refused here, without contacting the server.
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import dataclass, field
from typing import Any

from mcp import Client
from mcp.client.stdio import StdioServerParameters

from eil.server import META_CALL_ID, META_RUN_ID


def default_server_params() -> StdioServerParameters:
    """Launch `python -m eil.server` with only the two least-privilege DSNs in its environment."""
    env = {k: os.environ[k] for k in ("EIL_READER_DSN", "EIL_AUDIT_DSN") if k in os.environ}
    env["PATH"] = os.environ.get("PATH", "")
    return StdioServerParameters(command=sys.executable, args=["-m", "eil.server"], env=env)


@dataclass
class ToolOutcome:
    name: str
    arguments: dict
    client_call_id: str
    ok: bool
    structured: dict | None
    text: str
    duration_ms: int
    refused_locally: bool = False

    def as_tool_result(self) -> dict[str, Any]:
        """The Messages API `tool_result` block returned to Claude."""
        body = json.dumps(self.structured, separators=(",", ":")) if self.ok else self.text
        block: dict[str, Any] = {"type": "tool_result", "tool_use_id": self.client_call_id, "content": body}
        if not self.ok:
            block["is_error"] = True
        return block


@dataclass
class McpToolbox:
    params: StdioServerParameters
    run_id: str
    call_timeout_s: float = 30.0
    tools: dict[str, Any] = field(default_factory=dict)
    excluded: list[str] = field(default_factory=list)
    _client: Client | None = None

    async def __aenter__(self) -> McpToolbox:
        self._client = Client(self.params, read_timeout_seconds=self.call_timeout_s)
        await self._client.__aenter__()
        listing = await self._client.list_tools()
        for tool in listing.tools:
            read_only = bool(tool.annotations and tool.annotations.read_only_hint)
            (self.tools.__setitem__(tool.name, tool) if read_only else self.excluded.append(tool.name))
        return self

    async def __aexit__(self, *exc) -> None:
        if self._client is not None:
            await self._client.__aexit__(*exc)

    def anthropic_tools(self) -> list[dict[str, Any]]:
        """Translate MCP tool definitions into Anthropic native tool definitions."""
        return [
            {
                "name": t.name,
                "description": " ".join((t.description or "").split()),
                "input_schema": t.input_schema,
            }
            for t in sorted(self.tools.values(), key=lambda t: t.name)  # stable order keeps the prompt cacheable
        ]

    async def call(self, name: str, arguments: dict, client_call_id: str) -> ToolOutcome:
        started = time.monotonic()
        if name not in self.tools:
            return ToolOutcome(
                name,
                arguments,
                client_call_id,
                False,
                None,
                f"Refused: '{name}' is not an available read-only tool. Available: "
                f"{', '.join(sorted(self.tools))}.",
                0,
                refused_locally=True,
            )
        if self._client is None:
            raise RuntimeError("McpToolbox used outside its async context")
        meta = {META_RUN_ID: self.run_id, META_CALL_ID: client_call_id}
        try:
            result = await self._client.call_tool(name, arguments, meta=meta)
        except Exception as exc:  # transport failure, timeout, server crash
            return ToolOutcome(
                name,
                arguments,
                client_call_id,
                False,
                None,
                f"Tool call failed: {type(exc).__name__}",
                int((time.monotonic() - started) * 1000),
            )
        text = "".join(getattr(c, "text", "") for c in result.content)
        ok = not result.is_error and result.structured_content is not None
        return ToolOutcome(
            name,
            arguments,
            client_call_id,
            ok,
            result.structured_content if ok else None,
            text,
            int((time.monotonic() - started) * 1000),
        )
