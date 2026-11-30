# Roadmap

States: **planned** · **implemented** · **locally tested** · **integration tested** · **deployed** · **validated with a live LLM**.

| Milestone | Scope | State |
| --- | --- | --- |
| 01 Financial Analytics MCP Server | Synthetic data, schema, least-privilege roles, 4 deterministic tools, audit, tests, MCP client demo | Implemented, locally tested (58 tests), demonstrated with a real MCP client. CI pending first run |
| 02 Claude tool calling via MCP | Claude (Anthropic API, native tool use) as the MCP client; question → tool calls → grounded answer; evaluation set of business questions with expected figures; cost and step limits | Planned |
| 03 Conversational BI | Follow-up questions, comparisons ("vs last year"), explicit "can't answer that" for unsupported requests; semantic layer of metric definitions | Planned |
| 04 Document retrieval | Receipts and invoices as documents; pgvector retrieval; match documents to expenses; missing-documentation report | Planned |
| 05 UI | Streamlit chat with tool-call transparency and audit view | Planned |
| 06 Private Minima import | Secure import of real expense records into a separate private database, outside this repository | Planned |
| 07 Consumer health company simulation | Synthetic ERP/finance, e-commerce, CRM, inventory, customer experience datasets and tools | Planned |
| 08 Deployment | Streamable HTTP transport with authentication, hosted demo | Planned |

## Known gaps carried from Milestone 01
- Audit log is append-only for the server but not hash-chained.
- SDK-level type mismatches (e.g. a string for `limit`) are rejected before reaching the audited layer.
- No caller identity in audit records yet (stdio, single local user).
- One database connection per call; pooling not needed at this scale.
