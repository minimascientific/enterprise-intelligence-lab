"""A small, hand-checked dataset. Expected values in the tests are worked out by hand below.

Rows 1-8 fall in Q1 2025; row 9 is just after it and row 10 just before it.

 id  date        vendor (category)                    cents   receipt
  1  2025-01-05  7  Alpine Scientific (Lab Supplies)  12000   yes
  2  2025-01-15  17 Juniper Bistro (Meals)              4550   MISSING
  3  2025-01-31  1  Foothill Commons (Rent)           240000   yes
  4  2025-02-01  7  Alpine Scientific (Lab Supplies)   8000   yes
  5  2025-02-14  8  PureLab Reagents (Lab Supplies)   30050   MISSING
  6  2025-02-28  18 Trailhead Coffee (Meals)            1225   yes
  7  2025-03-10  10 Meridian Instruments (Equipment) 500000   yes
  8  2025-03-31  7  Alpine Scientific (Lab Supplies)  10000   yes
  9  2025-04-01  17 Juniper Bistro (Meals)              9900   MISSING
 10  2024-12-31  7  Alpine Scientific (Lab Supplies)  99999   yes

Q1 2025 total  = 12000+4550+240000+8000+30050+1225+500000+10000 = 805825 cents = 8058.25
Q1 average     = 805825 / 8 = 100728.125 cents -> 1007.28
Q1 missing     = rows 2, 5 = 4550 + 30050 = 34600 cents = 346.00
Category shares (of 805825): Equipment 500000 -> 62.05 %, Rent 240000 -> 29.78 %,
                             Lab Supplies 60050 -> 7.45 %, Meals 5775 -> 0.72 %
Months: Jan 256550, Feb 39275 (-84.69 %), Mar 510000 (+1198.54 %)
Quarters: Q4-2024 99999, Q1-2025 805825 (+705.83 %), Q2-2025 9900 (-98.77 %)
"""

from datetime import date

from eil.synthetic import Expense


def _e(i, d, vendor, category, cents, receipt=True, account=1):
    return Expense(
        i,
        date.fromisoformat(d),
        vendor,
        category,
        account,
        cents,
        f"fixture row {i}",
        f"RCPT-FIX-{i:02d}" if receipt else None,
    )


FIXTURE = [
    _e(1, "2025-01-05", 7, 4, 12000),
    _e(2, "2025-01-15", 17, 8, 4550, receipt=False),
    _e(3, "2025-01-31", 1, 1, 240000, account=2),
    _e(4, "2025-02-01", 7, 4, 8000),
    _e(5, "2025-02-14", 8, 4, 30050, receipt=False),
    _e(6, "2025-02-28", 18, 8, 1225),
    _e(7, "2025-03-10", 10, 5, 500000, account=2),
    _e(8, "2025-03-31", 7, 4, 10000),
    _e(9, "2025-04-01", 17, 8, 9900, receipt=False),
    _e(10, "2024-12-31", 7, 4, 99999),
]
