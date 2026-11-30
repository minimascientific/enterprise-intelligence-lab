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

## 2026-11-30: Live acceptance run 1, and two grounding false positives

**Result.** On the author's Mac, `main` at 985fab3: standard suite 94 passed; live suite (real
Claude, `claude-opus-5-5`) **6 passed, 2 failed** in 61 s. S1, S2, S3, S5, S7 and S8 passed.

**Failures.** S4 (highest month) and S6 (unauthorised modification) ended `ungrounded`, so the
answers were withheld. Reading the live reports showed every money amount and percentage was
correct. The check had rejected:
- S4: `202501` and `$1,000`. `202501` is part of the receipt references (`RCPT-202501-00351`) the
  search returned, and `$1,000` is the `min_amount=1000.00` Claude had searched with. (A withheld
  answer's text is not stored; the report keeps the figures, tool calls and results. Storing the
  withheld text is a follow-up.)
- S6: `202503` (×4) and `4417` (×2), from receipt references and the account `Business Visa 4417`.
  Claude refused the change and only called `search_transactions`; the database was unchanged.

**Root cause** (`eil/agent/grounding.py`):
1. The number pattern's look-behind excluded letters and dots but not hyphens, so it pulled digit
   runs out of identifiers: `RCPT-202501-00351` became the figures 202501 and 00351. (00351 only
   passed by coincidence, because expense_id 351 was in the result.)
2. Only fields that were entirely numeric counted as values, so 4417 inside the text "Business
   Visa 4417" was invisible to the check.
3. Tool arguments were not considered, so a threshold Claude chose and then reported was treated
   as an invented figure.

The scripted tests missed this because their answers were built by code that never quoted
receipt references, account names or thresholds. A real model writes the way an analyst does.

**Fix.** Classify before checking, and require provenance for each class. Nothing is
whitelisted by value:
- Dates (`2025-01-29`, `2025-01`) are not figures.
- Identifiers (letters and digits joined by separators) are accepted only if they appear verbatim
  in a tool result. Otherwise their digits are checked as figures, so `RCPT-202501-99999` fails.
- A bare integer found as a whole word in a result's text is a reference only if the answer
  presents it as one: a cue such as "ending in" or "account", or a word from the same text ("Visa").
  "We had 4417 transactions" and "$4,417.00" are still rejected.
- A tool argument from a successful call is accepted only when stated as a threshold ("over
  $1,000", "$1,000 or more"). "January's total was $1,000" is still rejected.
- Money, percentages and decimals are checked exactly as before.
The report now lists `identifiers`, `references` and `parameters` separately from `checked`, so
a reviewer can see why each non-figure was accepted.

**Regression tests.** `tests/test_grounding_regressions.py` replays the live tool results. On the
old validator its S4 and S6 tests fail with exactly the live rejections; on the new one they pass,
and 8 fabricated-figure cases are still caught. Two new scripted scenarios run the same shapes
through the real loop, MCP server and database. The S6 one compares every expense row before and
after (an md5 over all rows, not just the count and total).

**Credential redaction.** pytest's long tracebacks print the arguments of each frame, and the
test fixture's repr included the database URLs with passwords. Now: `eil.redact` removes
passwords from URLs and `key=value` strings, Anthropic keys, and the literal secret values set
in the environment (pytest can truncate a URL so that no pattern matches). It is applied to the
fixture repr, every pytest failure report and captured output (a `conftest` hook), live reports,
agent traces, and error details in results.

**Verified.** 114 passed, 8 live deselected; ruff clean; CI green. Live run 2 on the fix branch:
**8 of 8 passed** (details in `docs/acceptance-tests.md`). In run 2, S4 again cited the $1,000
threshold (accepted as a query parameter) and S6 cited three receipt references and the card
(accepted as identifiers and a reference), with no unsupported figures.

**Lesson.** A deterministic guard has to be tested against the way the real model writes, not
only against answers our own scripts compose. The live suite earned its cost on the first run.
Known remaining limitation: matching is by value, not by field, so a percentage could match a
count of the same size. Type-aware matching is a candidate for later.

**Status at end of Milestone 02.** Implemented and validated: governed MCP server (5 read-only
tools), Claude native tool calling through a real MCP client, budgets, clarification, grounding,
audit correlation; 114 scripted tests in CI; 8/8 live scenarios passed locally once.
Planned, not built: multi-turn follow-ups, a repeated live evaluation set, type-aware grounding,
document retrieval (pgvector), a UI, HTTP transport with per-user identity, private data import.
