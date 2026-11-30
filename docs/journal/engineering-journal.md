# Engineering journal

Public technical journal. Personal interview notes stay in the private Career & Job Search workspace.

## 2026-11-30: Milestone 01, Financial Analytics MCP Server

**Objective.** Give an AI assistant governed, read-only access to small-business expense
analytics through MCP, starting with synthetic data.

**Reference material used.** Agentic Reliability Lab README, architecture and ADRs 0001–0003
(repository layout, uv/ruff/pytest/CI conventions, least-privilege roles, separate audit
records, "model proposes, code decides").

**What was built.** Seeded synthetic data generator (659 expenses, 2024–2025, 25 vendors,
13 categories); PostgreSQL schema with integer-cent money; two least-privilege roles; four
MCP tools with Pydantic contracts and versioned metric definitions; insert-only audit with
result hashes; MCP client demo; 58 tests.

**Verified.** 2026-11-30, locally against PostgreSQL 16.15, Python 3.12, mcp 2.3.0:
`pytest` 58 passed, `ruff check` clean, `eil-demo` lists 4 tools, returns structured results,
refuses 2 invalid calls, and all 6 calls appear in `audit.tool_calls`.

**Problems and decisions.**
- *MCP SDK v2 API.* The installed SDK is 2.3: `FastMCP` is now `MCPServer`, and the client has a
  high-level `Client`. Read the installed package rather than v1 examples. Pinned `<3` (ADR 0003).
- *Unaudited refusals.* The first end-to-end run showed that typing a tool argument as
  `Literal["month","quarter"]` or `date` makes the SDK reject bad values before our code
  sees them, so the refusal was never audited. Changed signatures to strings that advertise
  `format`/`enum` in the JSON schema, and kept strict validation in one audited layer.
- *Quarter intervals.* `'1 quarter'::interval` is not valid PostgreSQL. Replaced with an explicit
  3-month step, caught by the hand-computed quarterly trend test.
- *Rounding.* Python's `Decimal.quantize` defaults to banker's rounding while PostgreSQL rounds
  half away from zero. Set `ROUND_HALF_UP` explicitly so both layers agree.

**Limitations.** No LLM in the loop yet; audit not hash-chained; see roadmap.

**Next.** Milestone 02: Claude as the MCP client with native tool calling, plus an evaluation
set of business questions with expected figures from these tools.

## 2026-11-30: Milestone 02, Conversational BI (CLI)

**Objective.** A business user asks a question in plain English. Claude chooses MCP tools through
native tool calling, the MCP server runs governed SQL, and Claude answers with figures that can be
traced to tool results.

**Built.** `eil-ask` CLI; the agent loop (budgets, clarification tool, grounding check with one
correction, code-generated sources, JSON traces); MCP→Anthropic tool translation; correlation
ids in MCP `_meta` stored in `audit.tool_calls`; governed `compare_periods` tool; clear fail-closed
error when the audit write fails; ADRs 0004–0006.

**Verified.** 2026-11-30, locally: 94 tests passed (PostgreSQL 16.15, Python 3.12, mcp 2.3.0,
anthropic 2.14.0), ruff clean. The 8 acceptance scenarios pass with a scripted model through the real
MCP client, server, database and audit. **Not verified:** behaviour with real Claude. The live suite
(8 tests) exists but no API credential was available in the build environment.

**Problems and decisions.**
- *Comparisons need arithmetic.* Rather than let the model subtract, `compare_periods` returns the
  change, so the grounding check can stay strict (ADR 0005).
- *Number extraction.* `2025,` was first read as a figure because the regex allowed a trailing
  comma. Fixed with a proper thousands-group pattern, and a test now covers it.
- *Audit failure surfaced as a generic SDK error.* When the audit insert failed after a successful
  query, the SDK returned "Error executing tool". Now the server raises a clear "Audit log
  unavailable … fail closed" tool error, so the model can explain it.
- *The Anthropic SDK 2.x uses `httpx2`.* The request-shape test's mock transport imports it.
- *No silent fallback* to another model on refusal (ADR 0006, same as the ARL).

**Next.** Run `make test-live`; record results in `docs/acceptance-tests.md`. Then multi-turn
follow-ups and a larger evaluation set.
