"""Audit log for MCP tool calls.

Every call, including rejected ones, becomes one row in audit.tool_calls, written through a
role that can INSERT but cannot read, change or delete audit rows. The row holds the validated
arguments, the outcome, the row count, a SHA-256 of the exact result returned, and the timing.

Fail closed: if the audit row cannot be written, the tool returns an error instead of data.

Industrial analogy: the historian / event journal that records every operator command.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Literal

import psycopg
from psycopg.types.json import Jsonb

Status = Literal["ok", "invalid_input", "error"]


def result_sha256(payload: str) -> str:
    return hashlib.sha256(payload.encode()).hexdigest()


@dataclass
class AuditLogger:
    dsn: str
    server_name: str

    def record(
        self,
        *,
        tool_name: str,
        arguments: dict,
        status: Status,
        duration_ms: int,
        row_count: int | None = None,
        result_hash: str | None = None,
        error_message: str | None = None,
        run_id: str | None = None,
        client_call_id: str | None = None,
    ) -> uuid.UUID:
        call_id = uuid.uuid4()
        safe_args = json.loads(json.dumps(arguments, default=str))
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            conn.execute(
                "INSERT INTO audit.tool_calls (call_id, server_name, tool_name, arguments, status,"
                " row_count, result_sha256, duration_ms, error_message, run_id, client_call_id)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    call_id,
                    self.server_name,
                    tool_name,
                    Jsonb(safe_args),
                    status,
                    row_count,
                    result_hash,
                    duration_ms,
                    (error_message or "")[:500] or None,
                    run_id,
                    client_call_id,
                ),
            )
        return call_id
