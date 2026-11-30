"""Remove credentials from text before it is printed, logged or written to a report.

Two layers: patterns (passwords in connection URLs and key=value strings, Anthropic API keys),
and the literal secret values configured in this process's environment, which also catches a
password that appears out of context, for example in a truncated pytest assertion message.
"""

from __future__ import annotations

import os
import re

_PATTERNS = [
    (re.compile(r"(postgres(?:ql)?(?:\+\w+)?://[^:/@\s'\"]+:)[^@\s'\"]+@"), r"\1***@"),  # URL password
    (re.compile(r"(postgres(?:ql)?:[^\s'\"]*?\.\.\.)[^@\s'\"]*@"), r"\1***@"),  # pytest-truncated URL
    (re.compile(r"(\bpassword\s*=\s*)('[^']*'|\"[^\"]*\"|[^\s'\"]+)", re.IGNORECASE), r"\1***"),  # key=value
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]+"), "sk-ant-***"),  # Anthropic API keys
]
_SECRET_ENV = ("POSTGRES_PASSWORD", "EIL_READER_PASSWORD", "EIL_AUDIT_PASSWORD", "ANTHROPIC_API_KEY")
_DSN_ENV = ("EIL_ADMIN_DSN", "EIL_TEST_ADMIN_DSN", "EIL_READER_DSN", "EIL_AUDIT_DSN")
_DSN_PASSWORD = re.compile(r"://[^:/@\s]+:([^@\s]+)@|\bpassword\s*=\s*'?([^\s']+)")


def _known_secrets() -> set[str]:
    secrets = {os.environ.get(k, "") for k in _SECRET_ENV}
    for k in _DSN_ENV:
        for m in _DSN_PASSWORD.finditer(os.environ.get(k, "")):
            secrets.add(m.group(1) or m.group(2) or "")
    return {s for s in secrets if len(s) >= 4}  # never blank out short, common strings


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    for secret in sorted(_known_secrets(), key=len, reverse=True):
        text = text.replace(secret, "***")
    return text
