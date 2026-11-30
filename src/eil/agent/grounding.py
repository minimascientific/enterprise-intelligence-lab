"""Deterministic check that every financial figure in an answer came from a tool result.

The model may phrase, order and explain, but it may not introduce numbers. Each money amount,
percentage, decimal or large integer in the answer must equal a value returned by a tool (or
that value rounded to 0 or 1 decimal place, or its absolute value). Anything else is an
unsupported figure, and the agent will not show the answer.

Not every digit in an answer is a financial figure. Three kinds are classified first, and each
must still trace back to something concrete; nothing is accepted just for being a number:

- Dates (2025-01-29, 2025-01) are not figures and are not checked. Years and counts below 100
  are not checked either.
- Identifiers: tokens that mix letters and digits joined by separators, such as the receipt
  reference RCPT-202501-00351. One is accepted only if it appears verbatim in a tool result.
  If it does not, its digits are checked as ordinary figures, so an invented reference fails.
- References: a bare integer (no $, %, comma or decimal point) that appears as a whole word
  inside a text value of a tool result, such as 4417 in the account name "Business Visa 4417",
  and that the answer presents as a reference ("Visa 4417", "card ending 4417"). Money and
  percentages never qualify, so "$4,417" and "4417 transactions" are still checked strictly.
- Query parameters: a number the model passed as a tool argument in a successful call (for
  example min_amount=1000.00) is accepted only where the answer states it as a threshold
  ("over $1,000", "$1,000 or more"). Anywhere else it is checked like any other figure.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

_NUMBER = re.compile(r"(?<![\w.])(\$\s?)?(-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(\s?%)?")
_PLAIN_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")
_DATE = re.compile(r"(?<![\w-])\d{4}-\d{2}(?:-\d{2})?(?![\w-])")
_IDENTIFIER = re.compile(r"(?<![\w-])[A-Za-z0-9]+(?:[-_/][A-Za-z0-9]+)+(?![\w-])")
_COMPARATOR_BEFORE = re.compile(
    r"(?:above|over|exceeding|more than|greater than|at least|no less than|minimum of|"
    r"under|below|less than|at most|no more than|maximum of|threshold of|>=|<=|>|<|≥|≤)\s*$",
    re.IGNORECASE,
)
_COMPARATOR_AFTER = re.compile(
    r"^\s*(?:or (?:more|above|higher|greater|less|below|lower|under)|and (?:above|over|up|under|below)|\+)",
    re.IGNORECASE,
)


@dataclass
class GroundingReport:
    ok: bool
    checked: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    identifiers: list[str] = field(default_factory=list)  # found verbatim in a tool result
    references: list[str] = field(default_factory=list)  # bare integers inside result text
    parameters: list[str] = field(default_factory=list)  # thresholds the model queried with


@dataclass
class _Figure:
    raw: str
    value: Decimal
    start: int
    end: int
    bare_integer: bool


def _to_decimal(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None


def _figures(text: str, skip: list[tuple[int, int]] = ()) -> list[_Figure]:
    found = []
    for m in _NUMBER.finditer(text):
        if any(s <= m.start() < e for s, e in skip):
            continue
        dollar, digits, pct = m.group(1), m.group(2), m.group(3)
        value = _to_decimal(digits)
        if value is None:
            continue
        is_money_or_pct = bool(dollar or pct)
        has_format = "." in digits or "," in digits
        is_year = not has_format and 1900 <= abs(value) <= 2100
        if is_money_or_pct or has_format or (abs(value) >= 100 and not is_year):
            found.append(
                _Figure(m.group(0).strip(), abs(value), m.start(), m.end(), not (is_money_or_pct or has_format))
            )
    return found


def figures_in(text: str) -> list[tuple[str, Decimal]]:
    """Numbers in `text` that are material to a financial answer (no classification)."""
    return [(f.raw, f.value) for f in _figures(text)]


def _walk(node: Any, numbers: set[Decimal], strings: list[str]) -> None:
    if isinstance(node, dict):
        for v in node.values():
            _walk(v, numbers, strings)
    elif isinstance(node, list):
        for v in node:
            _walk(v, numbers, strings)
    elif isinstance(node, bool):
        return
    elif isinstance(node, int | float):
        numbers.add(abs(Decimal(str(node))))
    elif isinstance(node, str):
        if _PLAIN_NUMBER.match(node):
            numbers.add(abs(Decimal(node)))
        else:
            strings.append(node)


def _with_rounding(values: Iterable[Decimal]) -> set[Decimal]:
    out = set()
    for v in values:
        out.add(v)
        out.add(v.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        out.add(v.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    return {a.normalize() for a in out}


def allowed_values(results: list[dict], extra_texts: Iterable[str] = ()) -> set[Decimal]:
    base: set[Decimal] = set()
    for r in results:
        _walk(r, base, [])
    for t in extra_texts:  # numbers the user typed may be repeated back
        base.update(v for _, v in figures_in(t))
    return _with_rounding(base)


def _parameter_values(parameters: Iterable[dict]) -> set[Decimal]:
    values: set[Decimal] = set()
    for args in parameters:
        for v in args.values():
            if isinstance(v, bool):
                continue
            if isinstance(v, int | float) or (isinstance(v, str) and _PLAIN_NUMBER.match(v)):
                values.add(abs(Decimal(str(v))))
    return {v.normalize() for v in values}


_REFERENCE_CUE = re.compile(r"(?:ending(?: in)?|card|account|acct|reference|ref|number|no\.|#)\W*$", re.IGNORECASE)


def _is_reference(text: str, fig: _Figure, result_strings: list[str]) -> bool:
    """A bare integer that names something in a result ("Business Visa 4417"), not a quantity.

    It must appear as a whole word in a result's text, and the answer must present it as a
    reference: a cue such as "ending in" or "account" just before it, or a word from that same
    result text (e.g. "Visa"). "We had 4417 transactions" is not a reference and is checked.
    """
    word = re.compile(rf"(?<![\w.]){re.escape(fig.raw)}(?![\w.])")
    sources = [s for s in result_strings if word.search(s)]
    if not sources:
        return False
    before = text[max(0, fig.start - 40) : fig.start]
    if _REFERENCE_CUE.search(before):
        return True
    context = {w.lower() for w in re.findall(r"[A-Za-z]{3,}", before)}
    return any(w.lower() in context for s in sources for w in re.findall(r"[A-Za-z]{3,}", s))


def _stated_as_threshold(text: str, fig: _Figure) -> bool:
    return bool(_COMPARATOR_BEFORE.search(text[max(0, fig.start - 30) : fig.start])) or bool(
        _COMPARATOR_AFTER.match(text[fig.end : fig.end + 20])
    )


def check(
    answer: str, results: list[dict], question: str = "", parameters: Iterable[dict] = ()
) -> GroundingReport:
    """`results`: structured results of successful tool calls. `parameters`: their arguments."""
    allowed = allowed_values(results, [question])
    result_strings: list[str] = []
    for r in results:
        _walk(r, set(), result_strings)
    params = _parameter_values(parameters)
    report = GroundingReport(ok=True)

    skip = [m.span() for m in _DATE.finditer(answer)]
    for m in _IDENTIFIER.finditer(answer):
        token = m.group(0)
        if _DATE.fullmatch(token) or not (re.search(r"[A-Za-z]", token) and re.search(r"\d", token)):
            continue
        if any(token in s for s in result_strings):
            report.identifiers.append(token)
            skip.append(m.span())
        # otherwise the identifier's digits are checked below as ordinary figures

    for fig in _figures(answer, skip):
        report.checked.append(fig.raw)
        if fig.value.normalize() in allowed:
            continue
        if fig.bare_integer and _is_reference(answer, fig, result_strings):
            report.references.append(fig.raw)
            continue
        if fig.value.normalize() in params and _stated_as_threshold(answer, fig):
            report.parameters.append(fig.raw)
            continue
        report.unsupported.append(fig.raw)
    report.ok = not report.unsupported
    return report
