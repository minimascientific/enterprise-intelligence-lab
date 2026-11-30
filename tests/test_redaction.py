"""Credentials must not reach test output, live reports or agent traces."""

import json

from eil.agent.llm import ScriptedLLM, text
from eil.agent.loop import Agent
from eil.redact import redact
from tests.conftest import TestDb


def test_url_conninfo_and_api_key_are_redacted():
    raw = (
        "postgresql://eil_admin:s3cret-Pw@localhost:5442/eil "
        "user=eil_reader password=another-secret host=localhost "
        "key sk-ant-api03-AbC_def-123"
    )
    out = redact(raw)
    assert "s3cret-Pw" not in out and "another-secret" not in out and "AbC_def-123" not in out
    assert "postgresql://eil_admin:***@localhost:5442/eil" in out and "password=***" in out


def test_test_db_repr_hides_passwords():
    db = TestDb(
        "postgresql://eil_admin:admin-pw@localhost/x",
        "user=eil_reader password=reader-pw dbname=x",
        "user=eil_audit_writer password=audit-pw dbname=x",
    )
    shown = repr(db)
    assert "admin-pw" not in shown and "reader-pw" not in shown and "audit-pw" not in shown
    assert "eil_admin" in shown  # still useful for debugging


class _FailingToolbox:
    run_id = "run-redact"

    def anthropic_tools(self):
        return []

    async def call(self, *a, **k):  # pragma: no cover
        raise AssertionError


class _ExplodingLLM(ScriptedLLM):
    async def respond(self, **kwargs):
        raise RuntimeError("connection to postgresql://eil_reader:leaky-pw@localhost/eil failed")


def test_agent_error_detail_and_trace_are_redacted(tmp_path):
    import anyio

    agent = Agent(_ExplodingLLM([[text("unused")]]), trace_dir=tmp_path)
    result = anyio.run(agent.ask, "q", _FailingToolbox())
    assert result.status == "error" and "leaky-pw" not in (result.stop_detail or "")
    trace = (tmp_path / "run-redact.json").read_text()
    assert "leaky-pw" not in trace and json.loads(trace)["result"]["status"] == "error"


def test_configured_secret_is_redacted_even_out_of_context(monkeypatch):
    monkeypatch.setenv("EIL_TEST_ADMIN_DSN", "postgresql://eil_admin:Out0fContext@localhost:5442/postgres")
    out = redact("AssertionError: assert 'postgresql:/...Out0fContext@h/x' == 'nope'")
    assert "Out0fContext" not in out
