"""Test databases.

Database tests need a PostgreSQL server and an admin connection string:

    EIL_TEST_ADMIN_DSN=postgresql://eil_admin:...@localhost:5432/postgres uv run pytest

Two throwaway databases are created on that server and dropped afterwards:
- eil_test_fixture: the 10 hand-checked rows in tests/fixture_data.py
- eil_test_synth:   the full seeded synthetic dataset
Without EIL_TEST_ADMIN_DSN, database tests are skipped and pure-Python tests still run.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from eil.config import ServerSettings
from eil.db import bootstrap
from eil.redact import redact
from eil.server import ToolRunner
from tests.fixture_data import FIXTURE

ADMIN_DSN = os.environ.get("EIL_TEST_ADMIN_DSN")
READER_PW = "test-reader-only-not-a-secret"
AUDIT_PW = "test-audit-only-not-a-secret"


@dataclass
class TestDb:
    __test__ = False  # a fixture type, not a test class

    admin_dsn: str
    reader_dsn: str
    audit_dsn: str

    def __repr__(self) -> str:  # pytest prints fixture arguments in tracebacks: never the passwords
        dsns = f"admin_dsn={self.admin_dsn!r}, reader_dsn={self.reader_dsn!r}, audit_dsn={self.audit_dsn!r}"
        return redact(f"TestDb({dsns})")

    @property
    def settings(self) -> ServerSettings:
        return ServerSettings(reader_dsn=self.reader_dsn, audit_dsn=self.audit_dsn)

    def admin(self) -> psycopg.Connection:
        return psycopg.connect(self.admin_dsn, autocommit=True)

    def audit_rows(self) -> list[tuple]:
        with self.admin() as c:
            return c.execute(
                "SELECT tool_name, status, row_count, arguments, error_message, result_sha256"
                " FROM audit.tool_calls ORDER BY called_at, call_id"
            ).fetchall()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    """Redact credentials from failure output and captured stdout/stderr/log sections."""
    report = yield
    if report.longrepr is not None:
        report.longrepr = redact(str(report.longrepr))
    report.sections = [(title, redact(content)) for title, content in report.sections]
    return report


def _make_db(name: str, expenses) -> TestDb:
    if not ADMIN_DSN:
        pytest.skip("EIL_TEST_ADMIN_DSN not set: database tests skipped")
    with psycopg.connect(ADMIN_DSN, autocommit=True) as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    parts = conninfo_to_dict(ADMIN_DSN)
    admin = make_conninfo(**{**parts, "dbname": name})
    bootstrap.bootstrap(admin, READER_PW, AUDIT_PW, expenses)
    reader = make_conninfo(**{**parts, "dbname": name, "user": bootstrap.READER_ROLE, "password": READER_PW})
    audit = make_conninfo(**{**parts, "dbname": name, "user": bootstrap.AUDIT_ROLE, "password": AUDIT_PW})
    return TestDb(admin, reader, audit)


def _drop(name: str) -> None:
    with psycopg.connect(ADMIN_DSN, autocommit=True) as c:
        c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture(scope="session")
def fixture_db():
    db = _make_db("eil_test_fixture", FIXTURE)
    yield db
    _drop("eil_test_fixture")


@pytest.fixture(scope="session")
def synth_db():
    db = _make_db("eil_test_synth", None)
    yield db
    _drop("eil_test_synth")


@pytest.fixture
def runner(fixture_db) -> ToolRunner:
    return ToolRunner(fixture_db.settings)


@pytest.fixture
def reader(fixture_db):
    with psycopg.connect(fixture_db.reader_dsn) as conn:
        yield conn
