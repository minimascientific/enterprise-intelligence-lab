# Architecture

## Purpose

Let an AI assistant answer business questions from trusted data **without** being trusted
with the data: it can ask for a named, validated query, but it cannot write SQL, change data,
read the audit log or see credentials. Milestone 01 builds that boundary for small-business
expense analytics.

## Components (Milestone 01)

| Component | Responsibility | Trust |
| --- | --- | --- |
| MCP client (demo today; Claude in M02) | Chooses a tool and arguments | Untrusted input |
| `eil.server` | MCP protocol over stdio, tool registration, `ToolRunner` | Deterministic |
| `eil.finance.models` | Input and output contracts, validation | Deterministic |
| `eil.finance.metrics` | Fixed, parameterised SQL; metric definitions | Deterministic |
| `eil.audit` | One insert per call into `audit.tool_calls` | Deterministic, insert-only |
| PostgreSQL 16 | `finance` schema (data), `audit` schema (records), role enforcement | Enforces privileges |
| `eil.db.bootstrap` | Schema, roles, grants, synthetic load; run by an admin, never by the server | Admin, offline |

## Request path

```mermaid
sequenceDiagram
    participant C as MCP client
    participant S as eil-mcp (ToolRunner)
    participant F as finance.* (eil_reader)
    participant A as audit.tool_calls (eil_audit_writer)
    C->>S: tools/call search_transactions {args}
    S->>S: Pydantic validation
    alt invalid
        S->>A: INSERT status=invalid_input
        S-->>C: isError: "Invalid input. ..."
    else valid
        S->>F: fixed SQL, bound parameters, read-only transaction
        F-->>S: rows
        S->>A: INSERT status=ok, row_count, sha256(result)
        S-->>C: structuredContent (typed JSON)
    end
```

If the audit insert fails, the client gets an error instead of the result (fail closed).
If the query fails, the error is audited in full and the client gets only a call id.

## Data model

```mermaid
erDiagram
    categories ||--o{ expenses : classifies
    vendors    ||--o{ expenses : "paid to"
    accounts   ||--o{ expenses : "paid from"
    categories ||--o{ vendors  : "default for"
    expenses {
        bigint expense_id PK
        date txn_date
        int vendor_id FK
        smallint category_id FK
        smallint account_id FK
        bigint amount_cents "CHECK > 0"
        char3 currency "USD only"
        text description
        text receipt_ref "NULL = no document on file"
    }
```

`audit.tool_calls`: `call_id`, `called_at`, `server_name`, `tool_name`, `arguments` (jsonb),
`status` (`ok` / `invalid_input` / `error`), `row_count`, `result_sha256`, `duration_ms`,
`error_message`.

Design choices: money is integer cents (no floating point); a category is stored on each
expense, not only through the vendor, because real expenses get recategorised; `receipt_ref`
is the hook for the document-retrieval milestone (missing-documentation detection).

## MCP tool contracts

All dates are `YYYY-MM-DD`, ranges are inclusive and at most 1,098 days. Amounts in responses
are decimal strings with 2 places, USD. Every response carries `metric_version`
(`finance-metrics/1`), `source` and `currency`.

| Tool | Inputs | Output |
| --- | --- | --- |
| `expense_summary` | `start_date`, `end_date`, `category?` | `transaction_count`, `total_amount`, `average_amount`, `largest_amount`, `vendor_count`, `missing_receipt_count`, `missing_receipt_amount` |
| `category_breakdown` | `start_date`, `end_date` | `total_amount`, `categories[]` of {`category`, `transaction_count`, `total_amount`, `share_pct`}, largest first |
| `spending_trend` | `start_date`, `end_date`, `granularity` (`month`\|`quarter`), `category?` | `periods[]` of {`period_start`, `is_partial`, `transaction_count`, `total_amount`, `change_pct`}; empty periods included as zero |
| `search_transactions` | `start_date?`, `end_date?`, `vendor_contains?` (2–80 chars), `category?`, `min_amount?`, `max_amount?`, `missing_receipt_only`, `limit` (1–200, default 25) | `total_matches`, `returned`, `truncated`, `transactions[]`, newest first |

Refusals return an MCP tool error (`isError: true`) whose text begins `Invalid input.` and
names the field. An unknown category lists the valid names, so a model can correct itself.

## Validation layering

Tool signatures in `server.py` accept plain strings with the expected format advertised in the
JSON schema (`format: date`, `enum`). The strict checks live in one place,
`eil.finance.models`, so every refusal passes through `ToolRunner` and is audited. A pure type
mismatch (for example a string for `limit`) is still rejected by the SDK's own schema check
before it reaches the runner, and is therefore not audited. That gap is recorded in the roadmap.

## Deterministic control vs agentic AI

| Control-system idea | Here |
| --- | --- |
| Operator HMI can only issue commands the PLC program defines | The model can only call 4 defined tools with typed arguments |
| PLC validates setpoints against limits before acting | Pydantic validates ranges and limits before SQL |
| Read-only historian access for reporting clients | `eil_reader` with read-only sessions |
| Event journal of operator actions | `audit.tool_calls`, written by an insert-only role |
| Fail-safe state on loss of a safety function | No audit record, no data |

The difference: a PLC's program is the whole behaviour. Here, the *choice* of which tool to
call (Milestone 02 onwards) is probabilistic, so the guarantees have to hold for every possible
choice. That is why they live in the database and the tool layer, not in a prompt.

---

# Milestone 02: Conversational BI (Claude + MCP)

## Components added

| Component | Responsibility | Trust |
| --- | --- | --- |
| `eil.agent.cli` (`eil-ask`) | Command-line entry point, budgets from flags | Deterministic |
| `eil.agent.loop.Agent` | The loop: budgets, tool execution, clarification, grounding, sources, trace | Deterministic |
| `eil.agent.bridge.McpToolbox` | MCP client: discover tools (read-only only), translate to Anthropic format, call with correlation `_meta` | Deterministic |
| `eil.agent.llm.ClaudeLLM` | One Messages API request per step (`claude-opus-5-5`, adaptive thinking, effort `medium`) | Untrusted output |
| `eil.agent.grounding` | Checks every material figure in the answer against tool results | Deterministic |
| `eil.agent.prompts` | Versioned system prompt (`fin-analyst/1`) and the local `ask_clarification` tool | Configuration |
| MCP server (M01) | Unchanged controls; adds `compare_periods` and stores `run_id` / `client_call_id` | Deterministic |

## Data flow

```mermaid
sequenceDiagram
    participant U as User (CLI)
    participant A as Agent loop
    participant C as Claude (Messages API)
    participant M as MCP client
    participant S as eil-mcp server
    participant DB as PostgreSQL
    A->>M: tools/list
    M->>S: tools/list
    S-->>A: 5 tools + JSON Schemas (read-only)
    U->>A: question
    loop until answer, clarification or a budget is hit
        A->>C: system + tools (translated) + messages
        C-->>A: tool_use blocks (or final text)
        A->>M: tools/call name, args, _meta {eil.run_id, eil.client_call_id = tool_use.id}
        M->>S: JSON-RPC over stdio
        S->>DB: validate → fixed SQL (eil_reader) → audit row (eil_audit_writer)
        S-->>A: structuredContent or isError
        A->>C: tool_result blocks (JSON)
    end
    A->>A: grounding check (one correction allowed) and sources built from the calls
    A-->>U: answer + sources + status, run_id, tokens
```

## MCP vs native tool calling: two halves of one mechanism

| | MCP (Model Context Protocol) | Native tool calling (Messages API) |
| --- | --- | --- |
| What it is | A protocol between an AI *host* and a *tool server* | A feature of one model API |
| Defines | How tools are discovered (`tools/list`), invoked (`tools/call`) and described (JSON Schema, annotations, structured output) | How a model is *told* about tools (`tools`) and how it *asks* to use one (`tool_use` block, `tool_result` reply) |
| Who executes | The MCP server | Nobody: the model only asks; the application must execute |
| Portability | Any MCP host (Claude Desktop, Claude Code, our agent) can use the same server | Specific to the model API |
| Here | `eil-mcp` owns data access, validation, privileges and audit | Claude chooses tools and arguments and writes the answer |

The agent is the adapter: MCP tool definitions become Anthropic tool definitions, Claude's
`tool_use` becomes an MCP `tools/call`, and MCP `structuredContent` becomes a `tool_result`.

## Budgets and stop conditions

| Limit | Default | When hit |
| --- | --- | --- |
| Model calls | 8 | `budget_exhausted`, no figures |
| Tool calls | 8 | `budget_exhausted`, no figures |
| Tokens (input + output, whole run) | 150,000 | `budget_exhausted` |
| Wall-clock | 180 s (plus 30 s per MCP call, 120 s per API call) | `budget_exhausted` / `error` |

Other outcomes: `answered`, `clarification_needed` (the model called `ask_clarification`),
`tool_failure` (tools were attempted and none succeeded), `ungrounded` (answer withheld),
`model_refused`, `error`.

## Correlation

Every agent run has a `run_id`. Each MCP call carries `_meta = {"eil.run_id": run_id,
"eil.client_call_id": <Claude's tool_use id>}`. The server validates both (`^[A-Za-z0-9_.:-]{1,64}$`;
anything else is dropped, and the call is still audited) and stores them in `audit.tool_calls`.
The agent writes a full trace (`runs/<run_id>.json`, git-ignored) with the messages, tool calls,
usage and grounding report. `make audit-run RUN_ID=...` shows the server-side rows for one run.
