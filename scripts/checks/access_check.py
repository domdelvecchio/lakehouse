"""Phase 3 exit check (extended in phase 4): who can read and write what, from two engines.

The analyst's and bi's limits come from Polaris (namespace grants), so they hold
in Trino and in DuckDB alike. Trino adds one rule of its own: which Trino user may use
which Trino catalog (rules.json). A refusal counts only if the error says access was
denied, so that an unrelated failure cannot pass as a refusal.

Run: just access-check
"""
import re
import sys

from lab import duckdb_lake, trino_cursor

DENIED = re.compile(r"forbidden|not authori[sz]ed|access denied|permission|unauthori[sz]ed|\b40[13]\b", re.I)
results = []


def error_text(exc) -> str:
    """The error message plus, for Trino, the chain of causes (where Polaris's refusal is)."""
    parts = [str(exc)]
    info = getattr(exc, "failure_info", None) or {}
    while info:
        parts.append(f"{info.get('type', '')}: {info.get('message', '')}")
        info = info.get("cause") or {}
    return " ".join(" | ".join(parts).split())


def check(label, run, expect):
    """expect: 'allow' (must succeed) or 'deny' (must fail with an access error)."""
    try:
        run()
        outcome, detail = "allowed", ""
    except Exception as exc:  # noqa: BLE001 - classify any failure
        msg = error_text(exc)
        outcome = "denied" if DENIED.search(msg) else "error"
        detail = msg[:160]
    ok = (expect == "allow" and outcome == "allowed") or (expect == "deny" and outcome == "denied")
    results.append(ok)
    print(f"{'ok  ' if ok else 'FAIL'} {label:<58} expected {expect:<5} got {outcome}"
          + (f"\n       {detail}" if not ok and detail else ""))


def trino(user, sql, catalog=None, password=None):
    def run():
        cur = trino_cursor(user, catalog=catalog, password=password)
        cur.execute(sql)
        cur.fetchall()
    return run


def duck(principal, sql):
    def run():
        duckdb_lake(principal).execute(sql).fetchall()
    return run


print("Trino")
check("engineer reads bronze (lake_engineer)", trino("engineer", "SELECT count(*) FROM bronze.orders"), "allow")
check("analyst reads gold (lake_analyst)", trino("analyst", "SELECT count(*) FROM gold.fct_orders"), "allow")
check("analyst reads silver (lake_analyst)", trino("analyst", "SELECT count(*) FROM silver.orders"), "allow")
check("analyst reads bronze (lake_analyst) - Polaris refuses",
      trino("analyst", "SELECT count(*) FROM bronze.orders"), "deny")
check("analyst lists bronze tables - Polaris refuses", trino("analyst", "SHOW TABLES FROM bronze"), "deny")
check("analyst creates a table in gold - refused",
      trino("analyst", "CREATE TABLE gold.analyst_probe AS SELECT 1 AS x"), "deny")
check("analyst uses lake_engineer catalog - Trino rule refuses",
      trino("analyst", "SELECT count(*) FROM lake_engineer.bronze.orders"), "deny")
check("analyst with wrong password - login refused",
      trino("analyst", "SELECT 1", password="wrong-password"), "deny")
check("analyst reads metrics (lake_analyst)", trino("analyst", "SELECT count(*) FROM metrics.sales_monthly"), "allow")
check("superset reads metrics (lake_bi)", trino("superset", "SELECT count(*) FROM metrics.sales_monthly"), "allow")
check("superset reads gold (lake_bi) - Polaris refuses",
      trino("superset", "SELECT count(*) FROM gold.fct_orders"), "deny")
check("superset uses lake_analyst catalog - Trino rule refuses",
      trino("superset", "SELECT count(*) FROM lake_analyst.gold.fct_orders"), "deny")
check("ontop reads gold and semantic (lake_analyst)",
      trino("ontop", "SELECT count(*) FROM gold.fct_orders, semantic.customer_delivered_orders LIMIT 1"), "allow")
check("ontop reads bronze (lake_analyst) - Polaris refuses",
      trino("ontop", "SELECT count(*) FROM bronze.orders"), "deny")
check("ontop uses lake_engineer catalog - Trino rule refuses",
      trino("ontop", "SELECT count(*) FROM lake_engineer.gold.fct_orders"), "deny")
check("ai reads gold (lake_ai)", trino("ai", "SELECT count(*) FROM gold.fct_orders"), "allow")
for ns, table in (("semantic", "customer_delivered_orders"), ("metrics", "sales_monthly"), ("silver", "orders")):
    check(f"ai reads {ns} (lake_ai) - Polaris refuses", trino("ai", f"SELECT count(*) FROM {ns}.{table}"), "deny")
check("ai uses lake_analyst catalog - Trino rule refuses",
      trino("ai", "SELECT count(*) FROM lake_analyst.metrics.sales_monthly"), "deny")

print("DuckDB (same Polaris catalog, no Trino involved)")
check("engineer reads bronze", duck("engineer", "SELECT count(*) FROM lake.bronze.orders"), "allow")
check("analyst reads gold", duck("analyst", "SELECT count(*) FROM lake.gold.fct_orders"), "allow")
check("analyst reads bronze - Polaris refuses", duck("analyst", "SELECT count(*) FROM lake.bronze.orders"), "deny")
check("analyst creates a table in gold - Polaris refuses",
      duck("analyst", "CREATE TABLE lake.gold.analyst_probe AS SELECT 1 AS x"), "deny")
check("bi reads metrics", duck("bi", "SELECT count(*) FROM lake.metrics.sales_monthly"), "allow")
check("bi reads gold - Polaris refuses", duck("bi", "SELECT count(*) FROM lake.gold.fct_orders"), "deny")

passed = sum(results)
print(f"\n{passed}/{len(results)} access checks passed.")
sys.exit(0 if passed == len(results) else 1)
