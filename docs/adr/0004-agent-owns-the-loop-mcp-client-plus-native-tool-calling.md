# ADR 0004: The agent owns the loop: an MCP client feeding Claude's native tool calling

**Status:** accepted, 2026-11-30

## Context
Milestone 02 connects Claude to the Milestone 01 MCP server. Options:
1. **Our own loop** on the Messages API: discover tools with an MCP client, pass them to Claude as
   native tools, execute each `tool_use` through the MCP client, return `tool_result`s.
2. **Anthropic's MCP connector** (`mcp_servers` + `mcp_toolset`): the API calls a remote MCP server.
3. **SDK Tool Runner** or **Managed Agents**: the SDK or Anthropic runs the loop.

## Decision
Option 1, with `anthropic.AsyncAnthropic().messages.create` and the official MCP `Client` over stdio.

## Why
- The connector needs a publicly reachable HTTP server with authentication. Ours is a local stdio
  process next to a local database, and should stay that way until the deployment milestone.
- Every requirement in this milestone sits *between* the model's request and execution:
  read-only tool filtering, refusal of unknown tools, per-call correlation ids in MCP `_meta`,
  tool-call / model-call / token / time budgets, and the grounding check on the final answer.
  Owning the loop keeps them in one readable file (`eil/agent/loop.py`) and testable with a
  scripted model.
- It is the same pattern as the Agentic Reliability Lab (ADR 0002 there): code calls the model,
  and code executes.

## Consequences
- About 200 lines of loop code to maintain; no beta dependency.
- Tool definitions are not hand-written twice: `tools/list` → Anthropic `tools` is a mechanical
  translation (`McpToolbox.anthropic_tools`), so the server stays the single source of truth.
- Adaptive thinking is on by default for `claude-opus-5-5`; effort is set explicitly (`medium`).
  Thinking blocks are passed back unchanged, as the API requires.
