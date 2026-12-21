"""Phase 2 check: gold totals read by DuckDB equal the same totals computed by Trino
directly from the bronze (raw CSV) tables. Two engines, two layers, one catalog.

Run: just reconcile
"""
import sys

from lab import duckdb_lake, trino_cursor

# (label, DuckDB query on gold, Trino query on bronze). Both engines act as the engineer:
# the analyst cannot read bronze.
CHECKS = [
    ("orders", "SELECT count(*) FROM lake.gold.fct_orders",
     "SELECT count(*) FROM bronze.orders"),
    ("delivered orders", "SELECT count(*) FROM lake.gold.fct_orders WHERE order_status = 'delivered'",
     "SELECT count(*) FROM bronze.orders WHERE order_status = 'delivered'"),
    ("people (customer_unique_id)", "SELECT count(*) FROM lake.gold.dim_customer",
     "SELECT count(DISTINCT customer_unique_id) FROM bronze.customers"),
    ("sellers", "SELECT count(*) FROM lake.gold.dim_seller",
     "SELECT count(*) FROM bronze.sellers"),
    ("products", "SELECT count(*) FROM lake.gold.dim_product",
     "SELECT count(*) FROM bronze.products"),
    ("item price total", "SELECT round(sum(item_price_total), 2) FROM lake.gold.fct_orders",
     "SELECT round(sum(CAST(price AS decimal(12,2))), 2) FROM bronze.order_items"),
    ("freight total", "SELECT round(sum(freight_total), 2) FROM lake.gold.fct_daily_sales",
     "SELECT round(sum(CAST(freight_value AS decimal(12,2))), 2) FROM bronze.order_items"),
    ("payment total", "SELECT round(sum(payment_value), 2) FROM lake.gold.fct_payments",
     "SELECT round(sum(CAST(payment_value AS decimal(12,2))), 2) FROM bronze.order_payments"),
    ("delivered payment total", "SELECT round(sum(payment_total_delivered), 2) FROM lake.gold.fct_daily_sales",
     "SELECT round(sum(CAST(p.payment_value AS decimal(12,2))), 2) FROM bronze.order_payments p "
     "JOIN bronze.orders o ON o.order_id = p.order_id WHERE o.order_status = 'delivered'"),
]

con = duckdb_lake("engineer")
cur = trino_cursor("engineer")

failed = 0
for label, gold_sql, bronze_sql in CHECKS:
    gold = con.execute(gold_sql).fetchone()[0]
    cur.execute(bronze_sql)
    bronze = cur.fetchone()[0]
    ok = float(gold) == float(bronze)
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {label:<28} gold/duckdb={float(gold):>16,.2f}  bronze/trino={float(bronze):>16,.2f}")

sys.exit(1 if failed else 0)
