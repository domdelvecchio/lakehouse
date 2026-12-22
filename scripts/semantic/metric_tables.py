"""Builds the metric tables in lake_engineer.metrics from MetricFlow-generated SQL.

Superset (6.x) cannot query MetricFlow, so each table below is one MetricFlow query
(metrics x dimensions). `mf query --explain` writes the SQL, and Trino runs it as
CREATE OR REPLACE TABLE as the engineer. The business definitions therefore come only
from dbt/models/semantic, never from hand-written SQL.

Ratio metrics are stored next to their numerator and denominator, so a BI tool can
re-aggregate them correctly (sum the parts, then divide) instead of averaging ratios.

Usage (tools container): python /work/scripts/semantic/metric_tables.py [table ...]
"""
import re
import subprocess
import sys

from lab import trino_cursor

SALES = ["gmv", "gmv_plus_freight", "payments_delivered", "orders_placed", "delivered_orders",
         "items_sold", "average_order_value", "late_deliveries", "late_delivery_rate"]

# name -> (description, metrics, group-by)
TABLES = {
    "sales_monthly": (
        "Sales metrics by purchase month. Revenue is GMV (item prices of delivered orders).",
        SALES + ["reviews", "review_score_sum", "average_review_score"],
        ["metric_time__month"]),
    "sales_by_customer_state": (
        "Sales metrics by purchase month and the customer's state and region.",
        # payments reach customers only through orders (two hops), so they are not split here
        [m for m in SALES if m != "payments_delivered"], ["metric_time__month", "customer__state_code", "customer__region_name"]),
    "sales_by_category": (
        "GMV and items sold by purchase month and product category.",
        ["gmv", "gmv_plus_freight", "items_sold"],
        ["metric_time__month", "product__category_name_en"]),
    "sales_by_seller_state": (
        "GMV and items sold by purchase month and the seller's state and region.",
        ["gmv", "gmv_plus_freight", "items_sold"],
        ["metric_time__month", "seller__state_code", "seller__region_name"]),
    "payments_by_type": (
        "Payments of delivered orders by purchase month and payment type.",
        ["payments_delivered"], ["metric_time__month", "payment__payment_type"]),
    "customers_by_first_sale_month": (
        "People with a sale and repeat customers (more than one delivered order), by the month "
        "of their first delivered order.",
        ["customers_with_sale", "repeat_customers", "repeat_customer_rate"],
        ["metric_time__month"]),
    "customers_by_region": (
        "People with a sale and repeat customers by the customer's state and region "
        "(located by their most recent order).",
        ["customers_with_sale", "repeat_customers", "repeat_customer_rate"],
        ["customer__state_code", "customer__region_name"]),
}


def column_name(dimension: str) -> str:
    """metric_time__month -> month, customer__state_code -> customer_state_code."""
    if dimension.startswith("metric_time__"):
        return dimension.removeprefix("metric_time__")
    return dimension.replace("__", "_")


def explain(metrics: list[str], group_by: list[str]) -> str:
    run = subprocess.run(
        ["mf", "query", "--explain", "--metrics", ",".join(metrics), "--group-by", ",".join(group_by)],
        cwd="/work/dbt", capture_output=True, text=True)
    if run.returncode != 0 or "🔎 SQL" not in run.stdout:
        sys.exit(f"mf query failed for {metrics} by {group_by}:\n{run.stdout[-3000:]}\n{run.stderr[-3000:]}")
    sql = run.stdout.split("🔎 SQL", 1)[1].split("\n", 1)[1]   # drop the header line
    return re.sub(r"\x1b\[[0-9;]*m", "", sql).strip()


def build(cur, name: str) -> int:
    description, metrics, group_by = TABLES[name]
    select = [f"cast({d} as date) as {column_name(d)}" if d.startswith("metric_time__")
              else f"{d} as {column_name(d)}" for d in group_by] + metrics
    order = ", ".join(column_name(d) for d in group_by)
    sql = (f"create or replace table metrics.{name} as\n"
           f"select {', '.join(select)}\nfrom (\n{explain(metrics, group_by)}\n) mf\norder by {order}")
    cur.execute(sql)
    cur.fetchall()
    comment = f"{description} Generated from MetricFlow (dbt/models/semantic); do not edit."
    cur.execute(f"comment on table metrics.{name} is '{comment.replace(chr(39), chr(39) * 2)}'")
    cur.fetchall()
    cur.execute(f"select count(*) from metrics.{name}")
    return cur.fetchone()[0]


def main(names: list[str]) -> None:
    unknown = set(names) - set(TABLES)
    if unknown:
        sys.exit(f"Unknown table(s): {', '.join(sorted(unknown))}. Known: {', '.join(TABLES)}")
    cur = trino_cursor("engineer")
    for name in names or TABLES:
        print(f"metrics.{name:32} {build(cur, name):>6} rows")


if __name__ == "__main__":
    main(sys.argv[1:])
