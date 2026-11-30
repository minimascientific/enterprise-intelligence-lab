"""Runtime settings, read from environment variables (see .env.example).

The MCP server receives two connection strings and nothing else:
- EIL_READER_DSN: role `eil_reader`, SELECT on the finance tables, read-only sessions.
- EIL_AUDIT_DSN:  role `eil_audit_writer`, INSERT on audit.tool_calls only.
The admin DSN is used only by `eil-bootstrap` and tests, never by the server.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


class ConfigError(RuntimeError):
    pass


def _require(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise ConfigError(f"{name} is not set. Copy .env.example to .env and load it.")
    return value


@dataclass(frozen=True)
class ServerSettings:
    reader_dsn: str
    audit_dsn: str
    server_name: str = "eil-finance"

    @classmethod
    def from_env(cls) -> ServerSettings:
        return cls(reader_dsn=_require("EIL_READER_DSN"), audit_dsn=_require("EIL_AUDIT_DSN"))
