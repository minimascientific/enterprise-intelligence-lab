"""Create the schema, the least-privilege roles and the synthetic data.

Run as the database admin, never by the MCP server:

    uv run eil-bootstrap            # uses EIL_ADMIN_DSN, EIL_READER_PASSWORD, EIL_AUDIT_PASSWORD

Roles (see docs/security-and-governance.md):
- eil_reader        SELECT on finance.*; sessions default to read-only; 5 s statement timeout.
- eil_audit_writer  INSERT on audit.tool_calls; nothing else (no SELECT, UPDATE, DELETE).
"""

from __future__ import annotations

import os
import sys
from importlib.resources import files

import psycopg
from psycopg import sql

from eil import synthetic

READER_ROLE = "eil_reader"
AUDIT_ROLE = "eil_audit_writer"


def apply_schema(conn: psycopg.Connection) -> None:
    conn.execute(files("eil.db").joinpath("schema.sql").read_text())


def _ensure_role(conn: psycopg.Connection, role: str, password: str) -> None:
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
    verb = "ALTER" if exists else "CREATE"
    conn.execute(
        sql.SQL(verb + " ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD {}").format(
            sql.Identifier(role), sql.Literal(password)
        )
    )


def create_roles(conn: psycopg.Connection, reader_password: str, audit_password: str) -> None:
    db = conn.info.dbname
    _ensure_role(conn, READER_ROLE, reader_password)
    _ensure_role(conn, AUDIT_ROLE, audit_password)
    ident = sql.Identifier
    statements = [
        # Nobody gets anything by default; grant explicitly.
        sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident(db)),
        sql.SQL("REVOKE ALL ON SCHEMA public FROM PUBLIC"),
        sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA finance, audit FROM {}, {}").format(
            ident(READER_ROLE), ident(AUDIT_ROLE)
        ),
        # Reader: SELECT on finance tables only.
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(ident(db), ident(READER_ROLE)),
        sql.SQL("GRANT USAGE ON SCHEMA finance TO {}").format(ident(READER_ROLE)),
        sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA finance TO {}").format(ident(READER_ROLE)),
        sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(ident(READER_ROLE)),
        sql.SQL("ALTER ROLE {} SET statement_timeout = '5s'").format(ident(READER_ROLE)),
        # Audit writer: INSERT into audit.tool_calls only.
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(ident(db), ident(AUDIT_ROLE)),
        sql.SQL("GRANT USAGE ON SCHEMA audit TO {}").format(ident(AUDIT_ROLE)),
        sql.SQL("GRANT INSERT ON audit.tool_calls TO {}").format(ident(AUDIT_ROLE)),
        sql.SQL("ALTER ROLE {} SET statement_timeout = '5s'").format(ident(AUDIT_ROLE)),
    ]
    for stmt in statements:
        conn.execute(stmt)


def load_synthetic(conn: psycopg.Connection, expenses: list[synthetic.Expense] | None = None) -> int:
    """Replace all finance data with the synthetic dataset. Returns rows loaded."""
    expenses = synthetic.generate() if expenses is None else expenses
    conn.execute("TRUNCATE finance.expenses, finance.vendors, finance.accounts, finance.categories")
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO finance.categories VALUES (%s, %s, %s)", synthetic.CATEGORIES)
        cur.executemany("INSERT INTO finance.accounts VALUES (%s, %s, %s)", synthetic.ACCOUNTS)
        cur.executemany("INSERT INTO finance.vendors VALUES (%s, %s, %s)", synthetic.VENDORS)
        with cur.copy(
            "COPY finance.expenses (expense_id, txn_date, vendor_id, category_id, account_id,"
            " amount_cents, description, receipt_ref) FROM STDIN"
        ) as copy:
            for e in expenses:
                copy.write_row(
                    (
                        e.expense_id,
                        e.txn_date,
                        e.vendor_id,
                        e.category_id,
                        e.account_id,
                        e.amount_cents,
                        e.description,
                        e.receipt_ref,
                    )
                )
    return len(expenses)


def bootstrap(
    admin_dsn: str, reader_password: str, audit_password: str, expenses: list[synthetic.Expense] | None = None
) -> int:
    with psycopg.connect(admin_dsn, autocommit=False) as conn:
        apply_schema(conn)
        create_roles(conn, reader_password, audit_password)
        n = load_synthetic(conn, expenses)
        conn.commit()
    return n


def main() -> None:
    try:
        admin = os.environ["EIL_ADMIN_DSN"]
        reader_pw = os.environ["EIL_READER_PASSWORD"]
        audit_pw = os.environ["EIL_AUDIT_PASSWORD"]
    except KeyError as missing:
        sys.exit(f"{missing.args[0]} is not set. Copy .env.example to .env and load it.")
    n = bootstrap(admin, reader_pw, audit_pw)
    print(
        f"Schema and roles ready; loaded {n} synthetic expenses "
        f"(fingerprint {synthetic.fingerprint(synthetic.generate())[:12]})."
    )


if __name__ == "__main__":
    main()
