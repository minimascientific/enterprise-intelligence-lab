# ADR 0002: Two least-privilege database roles: a reader and an insert-only audit writer

**Status:** accepted, 2026-11-30

## Context
The server must read financial data and record every call. Putting both on one role would
let the process that answers questions also read or rewrite its own audit trail. Application
checks alone ("we only run SELECTs") are not a security boundary.

## Decision
- `eil_reader`: CONNECT, USAGE on `finance`, SELECT on `finance.*`.
  `default_transaction_read_only = on` and `statement_timeout = 5s` are set on the role, and
  the server also marks its connection read-only.
- `eil_audit_writer`: CONNECT, USAGE on `audit`, INSERT on `audit.tool_calls`. No SELECT, so the
  insert avoids `RETURNING`.
- Both roles: NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOINHERIT. PUBLIC privileges on the
  database and the `public` schema are revoked.
- The admin role is used only by `eil-bootstrap` and the tests. The MCP server process never
  receives it (the demo client strips it from the environment).
- Audit is fail closed: if the insert fails, the tool returns an error, not data.

## Consequences
- `tests/test_privileges.py` proves PostgreSQL itself refuses writes by the reader (even after
  it turns read-only mode off) and refuses reads, updates and deletes by the audit writer.
- One more connection per call. Negligible at this scale; pool both later if needed.
- The audit is append-only for the server but not tamper-evident against a database admin.
  Hash-chaining, as in the Agentic Reliability Lab, is on the roadmap.
