"""Deterministic synthetic expense data for a fictional small scientific services company.

"Bristlecone Analytical LLC" is invented. Vendors, amounts and descriptions are generated
from a seeded random number generator, so the same seed always produces byte-identical
data. That is what lets the tests assert exact expected values.

Patterns modelled (so trends and breakdowns have something real to find):
- fixed monthly costs (rent, software subscriptions), quarterly insurance and accounting
- variable operating costs (lab supplies, shipping, meals) with a Q4 lift
- occasional large equipment purchases and business trips (airfare + hotel + meals)
- about 15% volume growth from 2024 to 2025
- missing receipts: ~6% overall, higher for meals and travel
"""

from __future__ import annotations

import calendar
import hashlib
import random
from dataclasses import astuple, dataclass
from datetime import date

DEFAULT_SEED = 20261130
START_YEAR, END_YEAR = 2024, 2025

CATEGORIES: list[tuple[int, str, str]] = [
    (1, "Rent", "Lab and office lease"),
    (2, "Utilities", "Electricity, gas, water, internet"),
    (3, "Software & Subscriptions", "SaaS tools and data subscriptions"),
    (4, "Lab Supplies", "Consumables, reagents, glassware"),
    (5, "Equipment", "Instruments and capital equipment"),
    (6, "Shipping", "Courier and freight"),
    (7, "Travel", "Airfare, lodging, ground transport"),
    (8, "Meals", "Business meals"),
    (9, "Professional Services", "Accounting, legal, consulting"),
    (10, "Insurance", "Liability and property insurance"),
    (11, "Office Supplies", "Stationery and small office items"),
    (12, "Marketing", "Conferences, sponsorships, advertising"),
    (13, "Training", "Courses and certifications"),
]

ACCOUNTS: list[tuple[int, str, str]] = [
    (1, "Business Visa 4417", "credit_card"),
    (2, "Operating Checking", "checking"),
]

# vendor_id, name, default category id
VENDORS: list[tuple[int, str, int]] = [
    (1, "Foothill Commons Properties", 1),
    (2, "Front Range Power & Gas", 2),
    (3, "Summit Fiber Internet", 2),
    (4, "LedgerLeaf Accounting Cloud", 3),
    (5, "ChartWorks Analytics", 3),
    (6, "CodeHarbor Pro", 3),
    (7, "Alpine Scientific Supply", 4),
    (8, "PureLab Reagents", 4),
    (9, "Granite Glassware Co.", 4),
    (10, "Meridian Instruments", 5),
    (11, "Kestrel Calibration Systems", 5),
    (12, "Parcel Peak Couriers", 6),
    (13, "TransRocky Freight", 6),
    (14, "Bluebird Airways", 7),
    (15, "Riverside Suites Hotel", 7),
    (16, "MetroRide Transit", 7),
    (17, "Juniper Street Bistro", 8),
    (18, "Trailhead Coffee House", 8),
    (19, "Aspen & Oak CPAs", 9),
    (20, "Larkspur Legal Group", 9),
    (21, "Continental Mutual Insurance", 10),
    (22, "Paper Trail Office Goods", 11),
    (23, "Rocky Mountain Lab Expo", 12),
    (24, "SignalPoint Ads", 12),
    (25, "Quantitative Methods Institute", 13),
]


@dataclass(frozen=True)
class Expense:
    expense_id: int
    txn_date: date
    vendor_id: int
    category_id: int
    account_id: int
    amount_cents: int
    description: str
    receipt_ref: str | None


def _cents(rng: random.Random, low: float, high: float) -> int:
    return int(round(rng.uniform(low, high) * 100))


def _day(rng: random.Random, year: int, month: int) -> date:
    return date(year, month, rng.randint(1, calendar.monthrange(year, month)[1]))


def generate(seed: int = DEFAULT_SEED) -> list[Expense]:
    """Return the full synthetic dataset, sorted by date, with sequential ids."""
    rng = random.Random(seed)  # noqa: S311 - synthetic data, not cryptography
    raw: list[tuple[date, int, int, int, int, str, float]] = []
    # (date, vendor, category, account, cents, description, missing-receipt probability)

    def add(d, vendor, cents, desc, account=1, p_missing=0.04):
        category = next(c for v, _, c in VENDORS if v == vendor)
        raw.append((d, vendor, category, account, cents, desc, p_missing))

    for year in range(START_YEAR, END_YEAR + 1):
        growth = 1.0 if year == START_YEAR else 1.15
        for month in range(1, 13):
            q4 = 1.25 if month >= 10 else 1.0
            winter = 1.35 if month in (12, 1, 2) else 1.0
            first = date(year, month, 1)

            add(first, 1, 240000 if year == START_YEAR else 252000, "Monthly lease", account=2, p_missing=0)
            add(date(year, month, 12), 2, int(_cents(rng, 150, 230) * winter), "Electric and gas", 2, 0.02)
            add(date(year, month, 18), 3, 11999, "Business fiber 1 Gbps", 1, 0.02)
            add(date(year, month, 3), 4, 6500, "Accounting subscription", 1, 0.02)
            add(date(year, month, 7), 5, 14900, "Analytics workspace, 3 seats", 1, 0.02)
            add(date(year, month, 21), 6, 4800, "Developer tools", 1, 0.02)

            for _ in range(rng.randint(5, 9) + (1 if year > START_YEAR else 0)):
                vendor = rng.choice([7, 7, 8, 9])
                cents = int(_cents(rng, 35, 900) * q4 * growth)
                add(
                    _day(rng, year, month),
                    vendor,
                    cents,
                    rng.choice(
                        [
                            "Pipette tips and tubes",
                            "Reagent kit",
                            "Nitrile gloves, cases",
                            "Glassware set",
                            "Buffer solutions",
                            "Filter membranes",
                            "Sample vials",
                        ]
                    ),
                )

            for _ in range(rng.randint(4, 8)):
                vendor = rng.choice([12, 12, 12, 13])
                low, high = (12, 95) if vendor == 12 else (180, 650)
                add(_day(rng, year, month), vendor, int(_cents(rng, low, high) * q4), "Sample shipment")

            for _ in range(rng.randint(2, 5)):
                vendor = rng.choice([17, 18, 18])
                low, high = (45, 180) if vendor == 17 else (8, 32)
                add(_day(rng, year, month), vendor, _cents(rng, low, high), "Client meeting", p_missing=0.15)

            if rng.random() < 0.3:
                add(_day(rng, year, month), 22, _cents(rng, 25, 160), "Office supplies")

            if rng.random() < (0.18 * growth):
                vendor = rng.choice([10, 10, 11])
                add(
                    _day(rng, year, month),
                    vendor,
                    _cents(rng, 1800, 14000),
                    "Instrument purchase" if vendor == 10 else "Calibration service",
                    account=2,
                    p_missing=0.02,
                )

            if rng.random() < 0.45:  # a business trip
                start = date(year, month, rng.randint(1, 20))
                add(start, 14, _cents(rng, 280, 720), "Round-trip airfare", p_missing=0.10)
                nights = rng.randint(1, 4)
                add(
                    date(year, month, start.day + nights),
                    15,
                    _cents(rng, 140, 230) * nights,
                    f"Hotel, {nights} night(s)",
                    p_missing=0.10,
                )
                add(start, 16, _cents(rng, 15, 70), "Airport transfer", p_missing=0.25)
                for k in range(nights):
                    add(date(year, month, start.day + k), 17, _cents(rng, 30, 95), "Travel meal", p_missing=0.20)

            if month in (1, 4, 7, 10):
                add(date(year, month, 15), 19, 85000 if month == 1 else 45000, "Quarterly bookkeeping", 2, 0)
                add(date(year, month, 5), 21, 61250, "Quarterly liability premium", 2, 0)

            if rng.random() < 0.08:
                add(_day(rng, year, month), 20, _cents(rng, 600, 2500), "Contract review", 2, 0)
            if month in (3, 9):
                add(_day(rng, year, month), 23, _cents(rng, 900, 2400), "Exhibitor booth")
            if rng.random() < 0.15:
                add(_day(rng, year, month), 24, _cents(rng, 150, 600), "Online advertising")
            if month in (2, 6) or (year > START_YEAR and month == 11):
                add(_day(rng, year, month), 25, _cents(rng, 300, 1200), "Data analysis course")

    raw.sort(key=lambda r: (r[0], r[1], r[4]))
    expenses: list[Expense] = []
    for i, (d, vendor, category, account, cents, desc, p_missing) in enumerate(raw, start=1):
        receipt = None if rng.random() < p_missing else f"RCPT-{d:%Y%m}-{i:05d}"
        expenses.append(Expense(i, d, vendor, category, account, cents, desc, receipt))
    return expenses


def fingerprint(expenses: list[Expense]) -> str:
    """SHA-256 over every field of every row: proves two datasets are identical."""
    h = hashlib.sha256()
    for e in expenses:
        h.update(repr(astuple(e)).encode())
    return h.hexdigest()
