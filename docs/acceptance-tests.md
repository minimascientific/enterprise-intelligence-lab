# Acceptance tests: Milestone 01, Financial Analytics MCP Server

Criteria were agreed before implementation. "Evidence" names the automated test or artefact.
Verified locally 2026-11-30: `pytest` 58 passed against PostgreSQL 16.15; `eil-demo` run
captured in `docs/demo/milestone-01-demo-output.txt`.

| # | Criterion | Evidence | Result |
| --- | --- | --- | --- |
| AC1 | A synthetic dataset is generated deterministically from a seed and covers 2 years, all 13 categories, recurring and variable costs and missing receipts | `test_synthetic.py::test_generation_is_deterministic`, `::test_dataset_is_plausible` | Pass |
| AC2 | The schema stores money as integer cents with constraints and foreign keys | `src/eil/db/schema.sql` | Done |
| AC3 | `expense_summary`, `category_breakdown`, `spending_trend` and `search_transactions` return values equal to hand-computed expectations on a known fixture | `test_metrics_fixture.py` (15 tests) | Pass |
| AC4 | SQL totals over the full synthetic dataset equal an independent Python computation | `test_synthetic.py::test_sql_metrics_match_independent_python_totals` | Pass |
| AC5 | Invalid input (date order, range > 1,098 days, bad dates, unknown fields, limit outside 1–200, negative or 3-dp amounts, min > max, unknown category, unknown granularity) is refused before SQL runs, with a message naming the field | `test_validation.py`, `test_mcp_e2e.py::test_invalid_requests_return_tool_errors_not_data` | Pass |
| AC6 | User text cannot change the SQL (wildcards and quote/semicolon payloads are treated as literal text) | `test_metrics_fixture.py::test_search_treats_wildcards_and_quotes_as_text` | Pass |
| AC7 | The server's database role cannot write, even if it disables read-only mode; it cannot read the audit log | `test_privileges.py` | Pass |
| AC8 | The audit role can insert only; neither role has elevated attributes | `test_privileges.py` | Pass |
| AC9 | Every call (ok, invalid_input, error) creates one audit row with arguments, row count, result hash and duration; internal errors are not leaked; audit failure blocks the result | `test_audit.py` | Pass |
| AC10 | A real MCP client lists exactly 4 read-only tools with input and output schemas and gets structured results over stdio | `test_mcp_e2e.py`, demo output | Pass |
| AC11 | The server refuses to start without its configuration | `test_mcp_e2e.py::test_server_refuses_to_start_without_configuration` | Pass |
| AC12 | No private-data file types or secrets are tracked; `.gitignore` covers private data | `test_repo_hygiene.py`; gitleaks in CI | Pass (locally); CI pending first run |

Not covered in Milestone 01: behaviour with a real LLM choosing tools (Milestone 02 evaluation set).
