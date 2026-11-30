# Roadmap

States: **planned** · **implemented** · **locally tested** · **integration tested** · **deployed** · **validated with a live LLM**.

| Milestone | Scope | State |
| --- | --- | --- |
| 01 Financial Analytics MCP Server | Synthetic data, schema, least-privilege roles, 4 deterministic tools, audit, tests, MCP client demo | Implemented, locally tested (58 tests), demonstrated with a real MCP client, CI passing |
| 02 Conversational BI (CLI) | Claude native tool calling through a real MCP client; budgets; clarification; grounding check; code-generated sources; audit correlation; 8 acceptance scenarios | Implemented, locally tested with a scripted model (114 tests). Validated locally with live Claude: 8/8 (2026-11-30, run 2; run 1 found 2 grounding false positives, fixed) |
| 03 Multi-turn conversation and semantic layer | Follow-up questions with conversation memory, richer comparisons, metric catalogue the model can read, larger evaluation set | Planned |
| 04 Document retrieval | Receipts and invoices as documents; pgvector retrieval; match documents to expenses; missing-documentation report | Planned |
| 05 UI | Streamlit chat with tool-call transparency and audit view | Planned |
| 06 Private Minima import | Secure import of real expense records into a separate private database, outside this repository | Planned |
| 07 Consumer health company simulation | Synthetic ERP/finance, e-commerce, CRM, inventory, customer experience datasets and tools | Planned |
| 08 Deployment | Streamable HTTP transport with authentication, hosted demo | Planned |

## Known gaps carried from Milestone 02
- The grounding check proves a figure came from a tool, not that it is used in the right context.
- Single question per run (no conversation memory yet).
- Agent traces are local JSON files, not in the database.

## Known gaps carried from Milestone 01
- Audit log is append-only for the server but not hash-chained.
- SDK-level type mismatches (e.g. a string for `limit`) are rejected before reaching the audited layer.
- No caller identity in audit records yet (stdio, single local user).
- One database connection per call; pooling not needed at this scale.
