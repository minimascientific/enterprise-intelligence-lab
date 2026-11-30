"""Expected answers for the acceptance scenarios, computed independently of SQL.

Every value is derived in plain Python from the seeded synthetic generator, never from the
MCP server or the database, so a bug in a SQL metric cannot also hide in its expected value.
"""

from collections import defaultdict
from decimal import Decimal

from eil.synthetic import CATEGORIES, VENDORS, generate

_ROWS = generate()
_CAT = {cid: name for cid, name, _ in CATEGORIES}
_VENDOR = {vid: name for vid, name, _ in VENDORS}


def usd(cents: int) -> Decimal:
    return Decimal(cents) / 100


def fmt(cents: int) -> str:
    """How a correct answer writes the amount, e.g. $148,648.75."""
    return f"${usd(cents):,.2f}"


def year_rows(year: int):
    return [r for r in _ROWS if r.txn_date.year == year]


TOTAL_2025 = sum(r.amount_cents for r in year_rows(2025))

_by_cat_2025: dict[str, int] = defaultdict(int)
for r in year_rows(2025):
    _by_cat_2025[_CAT[r.category_id]] += r.amount_cents
TOP3_2025 = sorted(_by_cat_2025.items(), key=lambda kv: -kv[1])[:3]

SOFTWARE = "Software & Subscriptions"
SOFTWARE_2024 = sum(r.amount_cents for r in year_rows(2024) if _CAT[r.category_id] == SOFTWARE)
SOFTWARE_2025 = sum(r.amount_cents for r in year_rows(2025) if _CAT[r.category_id] == SOFTWARE)

_by_month_2025: dict[int, int] = defaultdict(int)
for r in year_rows(2025):
    _by_month_2025[r.txn_date.month] += r.amount_cents
PEAK_MONTH_2025 = max(_by_month_2025, key=_by_month_2025.get)
PEAK_MONTH_TOTAL = _by_month_2025[PEAK_MONTH_2025]
_peak_rows = [r for r in year_rows(2025) if r.txn_date.month == PEAK_MONTH_2025]
_peak_by_cat: dict[str, int] = defaultdict(int)
for r in _peak_rows:
    _peak_by_cat[_CAT[r.category_id]] += r.amount_cents
PEAK_TOP_CATEGORY = max(_peak_by_cat.items(), key=lambda kv: kv[1])
_largest = max(_peak_rows, key=lambda r: r.amount_cents)
PEAK_LARGEST = (_VENDOR[_largest.vendor_id], _largest.amount_cents)
