# ADR 0003: Official MCP Python SDK (v2, `MCPServer`), stdio transport first

**Status:** accepted, 2026-11-30

## Context
The tools must be usable by any MCP host (Claude Desktop, Claude Code, our own Claude
tool-calling client in Milestone 02). The installed SDK is `mcp` 2.3, where the v1 `FastMCP`
class became `mcp.server.mcpserver.MCPServer` and the client gained a high-level `Client`.

## Decision
- Build on the official SDK, pinned `mcp>=2.3,<3`.
- Return Pydantic models from tools, so the SDK publishes an `outputSchema` and returns
  `structuredContent`. Raise `ToolError` for refusals, so clients receive `isError: true`.
- Mark every tool `readOnlyHint=true, destructiveHint=false, idempotentHint=true, openWorldHint=false`.
- Start with stdio: the host launches the server as a local subprocess, so there is no network
  listener and no authentication to build yet. Streamable HTTP with OAuth comes when the
  server has to be shared (deployment milestone).

## Consequences
- The end-to-end test and the demo use the SDK's real `Client` over stdio, so they exercise the
  same protocol path as Claude Desktop.
- Pinning below 3 protects against another breaking rename. Upgrades are deliberate.
- Tool annotations are hints for hosts, not enforcement. Enforcement is ADR 0002.
