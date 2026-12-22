"""Phase 4 exit check: the business definitions give the reference values everywhere.

Sources compared:
  - MetricFlow (`mf query`, straight from the semantic models over gold)
  - the metric tables, read by Trino as the `superset` user (catalog lake_bi, Polaris principal bi)
  - the metric tables, read by DuckDB as the Polaris principal bi (no Trino involved)
  - Superset's chart data API, when Superset is running (`just up-semantic`)
Every metric table must also add up to the overall totals.

Run: just metrics-check
"""
import csv
import os
import subprocess
import sys
import tempfile

from lab import duckdb_lake, trino_cursor

# Agreed reference values (docs/IMPLEMENTATION.md, Business definitions).
EXPECTED = {
    "gmv": 13221498.11,
    "gmv_plus_freight": 15419773.75,
    "payments_delivered": 15422461.77,
    "delivered_orders": 96478,
    "late_deliveries": 6534,
    "customers": 96096,
    "customers_with_sale": 93358,
    "repeat_customers": 2801,
}
# Metric -> metric tables that must add up to its total.
TABLE_SUMS = {
    "gmv": ["sales_monthly", "sales_by_customer_state", "sales_by_category", "sales_by_seller_state"],
    "gmv_plus_freight": ["sales_monthly", "sales_by_customer_state", "sales_by_category", "sales_by_seller_state"],
    "payments_delivered": ["sales_monthly", "payments_by_type"],
    "delivered_orders": ["sales_monthly", "sales_by_customer_state"],
    "late_deliveries": ["sales_monthly", "sales_by_customer_state"],
    "customers_with_sale": ["customers_by_first_sale_month", "customers_by_region"],
    "repeat_customers": ["customers_by_first_sale_month", "customers_by_region"],
}
results = []


def check(label, got, want):
    ok = got is not None and abs(float(got) - float(want)) < 0.005
    results.append(ok)
    print(f"{'ok  ' if ok else 'FAIL'} {label:<62} {got!s:>16}  expected {want}")


def metricflow():
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "mf.csv")
        subprocess.run(["mf", "query", "--metrics", ",".join(EXPECTED), "--csv", out, "--decimals", "6"],
                       cwd="/work/dbt", capture_output=True, text=True, check=True)
        with open(out) as f:
            return next(csv.DictReader(f))


print("MetricFlow")
row = metricflow()
for m, want in EXPECTED.items():
    check(f"mf query {m}", row[m], want)

print("Metric tables, Trino as superset (lake_bi)")
cur = trino_cursor("superset")
for m, tables in TABLE_SUMS.items():
    for t in tables:
        cur.execute(f"select sum({m}) from metrics.{t}")
        check(f"sum({m}) from metrics.{t}", round(cur.fetchone()[0], 2), EXPECTED[m])

print("Metric tables, DuckDB as bi")
duck = duckdb_lake("bi")
for m, tables in TABLE_SUMS.items():
    got = duck.execute(f"select sum({m}) from lake.metrics.{tables[0]}").fetchone()[0]
    check(f"sum({m}) from lake.metrics.{tables[0]}", round(float(got), 2), EXPECTED[m])
rate = duck.execute("select sum(late_deliveries) / sum(delivered_orders) from lake.metrics.sales_monthly").fetchone()[0]
check("late_delivery_rate re-aggregated from parts", round(rate, 6), round(6534 / 96478, 6))

from bi.superset_api import chart_totals  # noqa: E402

try:
    totals = chart_totals()
except ConnectionError as exc:   # Superset not running: report, do not fail
    print(f"Superset: skipped ({exc})")
else:
    print("Superset chart data API")
    for m, got in totals.items():
        check(f"Superset chart '{m}'", round(float(got), 2), EXPECTED[m])

passed = sum(results)
print(f"\n{passed}/{len(results)} metric checks passed.")
sys.exit(0 if passed == len(results) else 1)
