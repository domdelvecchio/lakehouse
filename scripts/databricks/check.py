"""Phase 7 check: Databricks holds the same data as the local lakehouse (just databricks-check).

Compares, Trino (local, user engineer) against the Databricks SQL warehouse:
  1. row counts of every silver, gold and semantic table dbt builds
  2. for every gold table: the sum of each numeric column, and the earliest and latest value
     of each timestamp column (catches a time zone shift: Trino's timestamp(6) has no zone,
     so Databricks must use timestamp_ntz)
  3. the reference values (docs/IMPLEMENTATION.md, Business definitions), computed from gold
  4. every dbt model on Databricks is a managed Iceberg table (seeds are Delta)
  5. the metric tables (schema metrics): row counts and the sum of every numeric column
  6. the metric views: the reference values through measure(), and three metrics by the
     customer's region against MetricFlow on the local lab (tests the views' joins)
Needs the local stack (`just up`, after `just pipeline` and `just semantic`), and on Databricks
`just dbt-databricks build`, `just databricks-metrics` and `just databricks-metric-views`.
"""
import json
import math
import sys
from pathlib import Path

from lab import trino_cursor
from workspace import CATALOG, Warehouse, client

MANIFEST = Path("/work/dbt/target-databricks/manifest.json")
LOCAL_CATALOG = "lake_engineer"
NUMERIC = ("int", "bigint", "smallint", "tinyint", "double", "float", "real", "decimal")
TIMESTAMP = ("timestamp",)

# Reference values: name -> (SQL over gold/semantic with {c} as the catalog, expected value).
REFERENCE = {
    "delivered_orders": ("select count(*) from {c}.gold.fct_orders where order_status = 'delivered'", 96478),
    "gmv": ("select sum(item_price_total) from {c}.gold.fct_orders where order_status = 'delivered'", 13221498.11),
    "gmv_plus_freight": ("select sum(item_price_total + freight_total) from {c}.gold.fct_orders where order_status = 'delivered'", 15419773.75),
    "payments_delivered": ("select sum(payment_total) from {c}.gold.fct_orders where order_status = 'delivered'", 15422461.77),
    "late_deliveries": ("select count(*) from {c}.gold.fct_orders where order_status = 'delivered' "
                        "and cast(delivered_to_customer_at as date) > cast(estimated_delivery_at as date)", 6534),
    "customers": ("select count(*) from {c}.gold.dim_customer", 96096),
    "customers_with_sale": ("select count(*) from {c}.semantic.customer_delivered_orders", 93358),
    "repeat_customers": ("select count(*) from {c}.semantic.customer_delivered_orders where delivered_orders > 1", 2801),
}

failures = []


def report(ok: bool, name: str, detail: str) -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {name:<52} {detail}")
    if not ok:
        failures.append(name)


def same(a, b) -> bool:
    if a is None or b is None:
        return a is b
    if isinstance(a, (int, float)) or isinstance(b, (int, float)) or hasattr(a, "as_integer_ratio"):
        return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-6)
    return a == b


def main() -> None:
    if not MANIFEST.exists():
        sys.exit("Run `just dbt-databricks build` first (no dbt/target-databricks/manifest.json).")
    nodes = json.loads(MANIFEST.read_text())["nodes"].values()
    models = sorted((n["schema"], n["name"]) for n in nodes
                    if n["resource_type"] == "model" and n["config"].get("materialized") == "table")

    trino = trino_cursor("engineer", LOCAL_CATALOG)
    w = client()
    dbx = Warehouse(w)

    def local(sql: str):
        trino.execute(sql)
        return trino.fetchall()

    print("1. Row counts")
    for schema, name in models:
        a = local(f"select count(*) from {LOCAL_CATALOG}.{schema}.{name}")[0][0]
        b = dbx.run(f"select count(*) from {CATALOG}.{schema}.{name}")[0][0]
        report(a == b, f"{schema}.{name}", f"local={a:,} databricks={b:,}")

    print("\n2. Gold column sums and timestamp ranges")
    for schema, name in models:
        if schema != "gold":
            continue
        cols = local(f"select column_name, data_type from {LOCAL_CATALOG}.information_schema.columns "
                     f"where table_schema = '{schema}' and table_name = '{name}' order by ordinal_position")
        exprs, labels = [], []
        for col, dtype in cols:
            if dtype.startswith(NUMERIC):
                exprs.append(f"sum({col})"); labels.append(f"sum({col})")
            elif dtype.startswith(TIMESTAMP):
                exprs += [f"min({col})", f"max({col})"]; labels += [f"min({col})", f"max({col})"]
        if not exprs:
            continue
        select = ", ".join(exprs)
        a = local(f"select {select} from {LOCAL_CATALOG}.{schema}.{name}")[0]
        b = dbx.run(f"select {select} from {CATALOG}.{schema}.{name}")[0]
        diffs = [f"{l}: {x} vs {y}" for l, x, y in zip(labels, a, b) if not same(x, y)]
        report(not diffs, f"{schema}.{name}", f"{len(labels)} aggregates equal" if not diffs else "; ".join(diffs[:3]))

    print("\n3. Reference values")
    for metric, (sql, expected) in REFERENCE.items():
        a = local(sql.format(c=LOCAL_CATALOG))[0][0]
        b = dbx.run(sql.format(c=CATALOG))[0][0]
        ok = same(a, expected) and same(b, expected)
        report(ok, metric, f"expected={expected:,} local={a:,} databricks={b:,}")

    print("\n4. Table format on Databricks")
    for schema, name in models:
        provider = [r[1] for r in dbx.run(f"describe extended {CATALOG}.{schema}.{name}")
                    if str(r[0]).strip().lower() == "provider"]
        report(provider == ["iceberg"], f"{schema}.{name}", f"provider={provider[0] if provider else '?'}")

    print("\n5. Metric tables")
    for (name,) in local(f"select table_name from {LOCAL_CATALOG}.information_schema.tables "
                         f"where table_schema = 'metrics' order by 1"):
        cols = local(f"select column_name, data_type from {LOCAL_CATALOG}.information_schema.columns "
                     f"where table_schema = 'metrics' and table_name = '{name}' order by ordinal_position")
        sums = [f"sum({c})" for c, t in cols if t.startswith(NUMERIC)]
        select = ", ".join(["count(*)"] + sums)
        a = local(f"select {select} from {LOCAL_CATALOG}.metrics.{name}")[0]
        b = dbx.run(f"select {select} from {CATALOG}.metrics.{name}")[0]
        diffs = [f"{l}: {x} vs {y}" for l, x, y in zip(["rows"] + sums, a, b) if not same(x, y)]
        report(not diffs, f"metrics.{name}", f"{a[0]:,} rows, {len(sums)} column sums equal" if not diffs else "; ".join(diffs[:3]))

    print("\n6. Metric views")
    view_of = {"delivered_orders": "mv_orders", "late_deliveries": "mv_orders", "customers": "mv_orders",
               "gmv": "mv_order_items", "gmv_plus_freight": "mv_order_items",
               "payments_delivered": "mv_payments",
               "customers_with_sale": "mv_customer_sales", "repeat_customers": "mv_customer_sales"}
    for metric, view in view_of.items():
        value = dbx.run(f"select measure({metric}) from {CATALOG}.metrics.{view}")[0][0]
        report(same(value, REFERENCE[metric][1]), f"{view}: {metric}", f"expected={REFERENCE[metric][1]:,} view={value:,}")
    from semantic.mf_sql import query_sql  # MetricFlow on the local lab, for the breakdown
    for view, metrics in {"mv_order_items": ["gmv"], "mv_orders": ["delivered_orders", "late_delivery_rate"],
                          "mv_customer_sales": ["repeat_customers"]}.items():
        want = {r[0]: r[1:] for r in local(query_sql("local", metrics, ["customer__region_name"]))}
        got = {r[0]: tuple(r[1:]) for r in dbx.run(
            f"select customer__region_name, {', '.join(f'measure({m})' for m in metrics)} "
            f"from {CATALOG}.metrics.{view} group by 1")}
        diffs = [f"{k}: {want.get(k)} vs {got.get(k)}" for k in set(want) | set(got)
                 if not (k in want and k in got and all(same(x, y) for x, y in zip(want[k], got[k])))]
        report(not diffs, f"{view}: {', '.join(metrics)} by region", f"{len(want)} regions equal MetricFlow" if not diffs else "; ".join(diffs[:2]))

    dbx.close()
    print(f"\n{'All checks passed' if not failures else f'{len(failures)} check(s) failed'}.")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
