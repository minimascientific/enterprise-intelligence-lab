"""Guard rails against committing private data, credentials or personal documents."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_SUFFIXES = {
    ".csv",
    ".xlsx",
    ".xls",
    ".ofx",
    ".qfx",
    ".qbo",
    ".pdf",
    ".docx",
    ".doc",
    ".env",
    ".pem",
    ".key",
    ".p12",
    ".sqlite",
    ".db",
    ".dump",
    ".bak",
}
FORBIDDEN_DIRS = ("private/", "data/private/", "imports/")
SECRET_PATTERNS = [
    re.compile(p)
    for p in (
        r"sk-ant-[A-Za-z0-9_-]{10,}",  # Anthropic API key
        r"AKIA[0-9A-Z]{16}",  # AWS access key id
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        r"postgres(?:ql)?://[^:\s]+:(?!\$|\{|<|change-me|test-)[^@\s]{6,}@",  # DSN with a literal password
    )
]


def _tracked() -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True)  # noqa: S603,S607
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [p for p in out.stdout.splitlines() if p]


def test_no_private_data_files_tracked():
    bad = [p for p in _tracked() if Path(p).suffix.lower() in FORBIDDEN_SUFFIXES or p.startswith(FORBIDDEN_DIRS)]
    assert bad == [], f"private-looking files are tracked: {bad}"


def test_no_secrets_in_tracked_files():
    hits = []
    for p in _tracked():
        path = ROOT / p
        if not path.is_file() or path.stat().st_size > 1_000_000:
            continue
        text = path.read_text(errors="ignore")
        hits += [f"{p}: {pat.pattern}" for pat in SECRET_PATTERNS if pat.search(text)]
    assert hits == []


def test_gitignore_excludes_private_material():
    rules = (ROOT / ".gitignore").read_text()
    for rule in (".env", "private/", "data/private/", "*.csv", "*.xlsx", "*.pdf"):
        assert rule in rules
