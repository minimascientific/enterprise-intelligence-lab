# Metric definitions (`finance-metrics/1`)

All metrics are computed in SQL from `finance.expenses` by `src/eil/finance/metrics.py`.
Ranges are inclusive of both dates. Money is stored as integer cents and returned as USD
decimal strings with 2 places. Rounding is half away from zero.

| Metric | Definition |
| --- | --- |
| `transaction_count` | Number of expense rows in range (and category, if given) |
| `total_amount` | Σ `amount_cents` / 100 |
| `average_amount` | `total_amount` / `transaction_count`, rounded to the cent; null when there are no rows |
| `largest_amount` | Maximum single expense; null when there are no rows |
| `vendor_count` | Distinct vendors in range |
| `missing_receipt_count` / `_amount` | Rows where `receipt_ref IS NULL`, count and sum |
| `share_pct` | 100 × category total / range total, 2 dp. Shares may not sum to exactly 100.00 because of rounding |
| `period_start` | `date_trunc('month' \| 'quarter', txn_date)`. Periods with no rows appear with zero totals |
| `is_partial` | The requested range starts after or ends before the period's own boundaries |
| `change_pct` | 100 × (this period − previous period) / previous period, 2 dp. Null for the first period, or when the previous period's total is 0 |

Changing a definition means bumping `METRIC_VERSION` in `finance/models.py`, updating this
file, and updating the hand-computed fixture tests.
