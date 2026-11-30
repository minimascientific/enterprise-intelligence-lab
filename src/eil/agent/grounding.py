"""Deterministic check that every financial figure in an answer came from a tool result.

The model may phrase, order and explain, but it may not introduce numbers. Each money amount,
percentage, decimal or large integer in the answer must equal a value returned by a tool (or
that value rounded to 0 or 1 decimal place, or its absolute value). Years and small counts are
not checked. Anything else is an unsupported figure, and the agent will not show the answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

_NUMBER = re.compile(r"(?<![\w.])(\$\s?)?(-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(\s?%)?")
_PLAIN_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")


@dataclass
class GroundingReport:
    ok: bool
    checked: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)


def _to_decimal(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None


def figures_in(text: str) -> list[tuple[str, Decimal]]:
    """Numbers in `text` that are material to a financial answer."""
    found = []
    for m in _NUMBER.finditer(text):
        dollar, digits, pct = m.group(1), m.group(2), m.group(3)
        value = _to_decimal(digits)
        if value is None:
            continue
        is_money_or_pct = bool(dollar or pct)
        has_format = "." in digits or "," in digits
        is_year = not has_format and 1900 <= abs(value) <= 2100
        if is_money_or_pct or has_format or (abs(value) >= 100 and not is_year):
            found.append((m.group(0).strip(), abs(value)))
    return found


def _walk(node: Any, out: set[Decimal]) -> None:
    if isinstance(node, dict):
        for v in node.values():
            _walk(v, out)
    elif isinstance(node, list):
        for v in node:
            _walk(v, out)
    elif isinstance(node, bool):
        return
    elif isinstance(node, int | float):
        out.add(abs(Decimal(str(node))))
    elif isinstance(node, str) and _PLAIN_NUMBER.match(node):
        out.add(abs(Decimal(node)))


def allowed_values(results: list[dict], extra_texts: list[str] = ()) -> set[Decimal]:
    base: set[Decimal] = set()
    for r in results:
        _walk(r, base)
    for t in extra_texts:  # numbers the user typed may be repeated back
        base.update(v for _, v in figures_in(t))
    allowed = set(base)
    for v in base:
        allowed.add(v.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        allowed.add(v.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    return {a.normalize() for a in allowed}


def check(answer: str, results: list[dict], question: str = "") -> GroundingReport:
    allowed = allowed_values(results, [question])
    report = GroundingReport(ok=True)
    for raw, value in figures_in(answer):
        report.checked.append(raw)
        if value.normalize() not in allowed:
            report.unsupported.append(raw)
    report.ok = not report.unsupported
    return report
