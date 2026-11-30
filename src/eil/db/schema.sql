-- Enterprise Intelligence Lab: finance schema (milestone 01).
-- Synthetic data only. Applied by `eil-bootstrap` as the admin role; idempotent.

CREATE SCHEMA IF NOT EXISTS finance;
CREATE SCHEMA IF NOT EXISTS audit;

CREATE TABLE IF NOT EXISTS finance.categories (
    category_id   smallint PRIMARY KEY,
    name          text NOT NULL UNIQUE,
    description   text NOT NULL
);

CREATE TABLE IF NOT EXISTS finance.accounts (
    account_id    smallint PRIMARY KEY,
    name          text NOT NULL UNIQUE,
    account_type  text NOT NULL CHECK (account_type IN ('credit_card', 'checking'))
);

CREATE TABLE IF NOT EXISTS finance.vendors (
    vendor_id            integer PRIMARY KEY,
    name                 text NOT NULL UNIQUE,
    default_category_id  smallint NOT NULL REFERENCES finance.categories
);

-- One row per expense transaction. Money is integer cents: no floating point anywhere.
CREATE TABLE IF NOT EXISTS finance.expenses (
    expense_id     bigint   PRIMARY KEY,
    txn_date       date     NOT NULL,
    vendor_id      integer  NOT NULL REFERENCES finance.vendors,
    category_id    smallint NOT NULL REFERENCES finance.categories,
    account_id     smallint NOT NULL REFERENCES finance.accounts,
    amount_cents   bigint   NOT NULL CHECK (amount_cents > 0),
    currency       char(3)  NOT NULL DEFAULT 'USD' CHECK (currency = 'USD'),
    description    text     NOT NULL,
    receipt_ref    text     NULL   -- NULL means no supporting document is on file
);
CREATE INDEX IF NOT EXISTS expenses_txn_date_idx ON finance.expenses (txn_date);
CREATE INDEX IF NOT EXISTS expenses_category_idx ON finance.expenses (category_id, txn_date);

-- Append-only record of every MCP tool call. The server's audit role may INSERT only.
CREATE TABLE IF NOT EXISTS audit.tool_calls (
    call_id       uuid        PRIMARY KEY,
    called_at     timestamptz NOT NULL DEFAULT now(),
    server_name   text        NOT NULL,
    tool_name     text        NOT NULL,
    arguments     jsonb       NOT NULL,
    status        text        NOT NULL CHECK (status IN ('ok', 'invalid_input', 'error')),
    row_count     integer     NULL,
    result_sha256 char(64)    NULL,
    duration_ms   integer     NOT NULL,
    error_message text        NULL
);
CREATE INDEX IF NOT EXISTS tool_calls_called_at_idx ON audit.tool_calls (called_at);

-- Milestone 02: correlate MCP calls with the agent run and the model's tool_use id.
ALTER TABLE audit.tool_calls ADD COLUMN IF NOT EXISTS run_id text NULL CHECK (length(run_id) <= 64);
ALTER TABLE audit.tool_calls ADD COLUMN IF NOT EXISTS client_call_id text NULL CHECK (length(client_call_id) <= 64);
CREATE INDEX IF NOT EXISTS tool_calls_run_id_idx ON audit.tool_calls (run_id);
