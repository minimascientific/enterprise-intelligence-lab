"""Least privilege, enforced by PostgreSQL itself rather than by application code."""

import psycopg
import pytest
from psycopg import errors

pytestmark = pytest.mark.db

WRITES = [
    "INSERT INTO finance.categories VALUES (99, 'X', 'x')",
    "UPDATE finance.expenses SET amount_cents = 1",
    "DELETE FROM finance.expenses",
    "TRUNCATE finance.expenses",
    "CREATE TABLE public.sneaky (id int)",
    "CREATE TABLE finance.sneaky (id int)",
]


@pytest.mark.parametrize("stmt", WRITES)
def test_reader_cannot_write_even_outside_read_only_mode(fixture_db, stmt):
    with psycopg.connect(fixture_db.reader_dsn, autocommit=True) as c:
        c.execute("SET default_transaction_read_only = off")  # the role default is on; remove it
        with pytest.raises((errors.InsufficientPrivilege, errors.ReadOnlySqlTransaction)):
            c.execute(stmt)


def test_reader_sessions_are_read_only_by_default(fixture_db):
    with psycopg.connect(fixture_db.reader_dsn) as c:
        assert c.execute("SHOW default_transaction_read_only").fetchone()[0] == "on"
        assert c.execute("SHOW statement_timeout").fetchone()[0] == "5s"


def test_reader_cannot_see_audit_log(fixture_db):
    with psycopg.connect(fixture_db.reader_dsn) as c, pytest.raises(errors.InsufficientPrivilege):
        c.execute("SELECT * FROM audit.tool_calls")


@pytest.mark.parametrize(
    "stmt",
    [
        "SELECT * FROM audit.tool_calls",
        "UPDATE audit.tool_calls SET status = 'ok'",
        "DELETE FROM audit.tool_calls",
        "SELECT * FROM finance.expenses",
    ],
)
def test_audit_writer_can_only_insert(fixture_db, stmt):
    with psycopg.connect(fixture_db.audit_dsn, autocommit=True) as c, pytest.raises(errors.InsufficientPrivilege):
        c.execute(stmt)


def test_roles_have_no_elevated_attributes(fixture_db):
    with fixture_db.admin() as c:
        rows = c.execute(
            "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls FROM pg_roles"
            " WHERE rolname IN ('eil_reader', 'eil_audit_writer')"
        ).fetchall()
    assert len(rows) == 2 and all(not any(r[1:]) for r in rows)
