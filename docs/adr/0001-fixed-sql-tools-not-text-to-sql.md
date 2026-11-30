# ADR 0001: Fixed, parameterised SQL tools instead of text-to-SQL

**Status:** accepted, 2026-11-30

## Context
Conversational BI can work in two ways. The model can write SQL against the schema
(text-to-SQL), or it can call a small set of tools that run queries engineers have written.
Business metrics must be identical every time they are asked for, traceable to a definition,
and safe against prompt injection and accidental expensive or destructive queries.

## Decision
The MCP server exposes named tools with typed arguments. Each tool runs fixed SQL from
`eil.finance.metrics`. User values are only ever bound parameters, and optional filters are
composed from constant SQL fragments with `psycopg.sql`. Metric definitions are versioned
(`metric_version` in every result) and documented in `docs/metrics.md`.

## Consequences
- The same question always gives the same number. Metrics are unit-testable against
  hand-computed values without any model.
- SQL injection has no path in: the model cannot supply SQL text.
- Questions outside the tool set cannot be answered. That is deliberate: the assistant should
  say so (handled in Milestone 02) rather than improvise a query. New questions mean new,
  reviewed tools, which is the governed-metrics / semantic-layer pattern.
- Later option: a read-only, allowlisted text-to-SQL tool for exploration, clearly labelled as
  ungoverned. Not planned for now.

Industrial analogy: an HMI exposes defined commands with limits; operators don't type ladder logic.
