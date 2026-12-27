"""Builds the metric tables (schema metrics) from MetricFlow-generated SQL.

Superset (6.x) cannot query MetricFlow, so each table below is one MetricFlow query
(metrics x dimensions). MetricFlow renders the SQL (mf_sql.py), and the platform runs it as
CREATE OR REPLACE TABLE: Trino as the engineer in lake_engineer.metrics (local), or the
Databricks SQL warehouse in lakehouse.metrics (phase 7, as managed Iceberg). The business
definitions therefore come only from dbt/models/semantic, never from hand-written SQL.

Ratio metrics are stored next to their numerator and denominator, so a BI tool can
re-aggregate them correctly (sum the parts, then divide) instead of averaging ratios.

Usage (tools container): python /work/scripts/semantic/metric_tables.py [--platform databricks] [table ...]
"""
import argparse
import sys

from mf_sql import query_sql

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


class Platform:
    """Where the metric tables go: run(sql) returns rows, quote() makes a string literal."""

    def __init__(self, name: str):
        self.name = name
        if name == "local":
            from lab import trino_cursor
            self._cur = trino_cursor("engineer")
            self.schema, self.using = "metrics", ""
        else:
            sys.path.insert(0, "/work/scripts/databricks")
            from workspace import CATALOG, Warehouse, client
            self._wh = Warehouse(client())
            self.schema, self.using = f"{CATALOG}.metrics", " using iceberg"

    def run(self, sql: str):
        if self.name == "local":
            self._cur.execute(sql)
            return self._cur.fetchall()
        return self._wh.run(sql)

    def quote(self, text: str) -> str:
        if self.name == "local":   # Trino doubles a quote; Databricks escapes it with a backslash
            return "'" + text.replace("'", "''") + "'"
        return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def build(platform: Platform, name: str) -> int:
    description, metrics, group_by = TABLES[name]
    select = [f"cast({d} as date) as {column_name(d)}" if d.startswith("metric_time__")
              else f"{d} as {column_name(d)}" for d in group_by] + metrics
    order = ", ".join(column_name(d) for d in group_by)
    table = f"{platform.schema}.{name}"
    platform.run(f"create or replace table {table}{platform.using} as\n"
                 f"select {', '.join(select)}\nfrom (\n{query_sql(platform.name, metrics, group_by)}\n) mf\norder by {order}")
    comment = f"{description} Generated from MetricFlow (dbt/models/semantic); do not edit."
    platform.run(f"comment on table {table} is {platform.quote(comment)}")
    return platform.run(f"select count(*) from {table}")[0][0]


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--platform", choices=["local", "databricks"], default="local")
    args.add_argument("tables", nargs="*")
    opts = args.parse_args()
    unknown = set(opts.tables) - set(TABLES)
    if unknown:
        sys.exit(f"Unknown table(s): {', '.join(sorted(unknown))}. Known: {', '.join(TABLES)}")
    platform = Platform(opts.platform)
    for name in opts.tables or TABLES:
        print(f"{platform.schema}.{name:32} {build(platform, name):>6} rows")


if __name__ == "__main__":
    main()