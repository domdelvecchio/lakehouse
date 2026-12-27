"""Phase 7 check: on Databricks each role reads what it may and nothing else (just databricks-access-check).

The Databricks counterpart of scripts/checks/access_check.py. Every role logs in as its service
principal (OAuth, with a secret created for this run and expiring after an hour) and:
  - reads one table of every schema it is granted
  - is refused on every other schema of the catalog (raw, bronze, and the rest)
  - is refused when it tries to write in a schema it can read
bi also reads the metric views (they run with their owner's rights, so bi sees GMV without
reading gold). A refusal counts only if the error says access was denied.
Needs `just databricks-grants`.
"""
import re
import sys

from roles import ROLES, connect_as, new_secret
from workspace import CATALOG, Warehouse, client

DENIED = re.compile(r"INSUFFICIENT_PERMISSIONS|PERMISSION_DENIED|does not have|not authori[sz]ed", re.I)
# One table per schema to read; raw holds only the volume, so its probe is the volume itself.
PROBE = {
    "raw": "select count(*) from read_files('/Volumes/{c}/raw/olist/olist_sellers_dataset.csv', format => 'csv')",
    "bronze": "select count(*) from {c}.bronze.orders",
    "silver": "select count(*) from {c}.silver.orders",
    "gold": "select count(*) from {c}.gold.fct_orders",
    "semantic": "select count(*) from {c}.semantic.customer_delivered_orders",
    "metrics": "select count(*) from {c}.metrics.sales_monthly",
}
results = []


def check(label: str, conn, stmt: str, expect: str) -> None:
    try:
        with conn.cursor() as cur:
            cur.execute(stmt)
            if cur.description:
                cur.fetchall()
        outcome, detail = "allowed", ""
    except Exception as exc:  # noqa: BLE001 - classify any failure
        msg = " ".join(str(exc).split())
        outcome, detail = ("denied" if DENIED.search(msg) else "error"), msg[:160]
    ok = outcome == {"allow": "allowed", "deny": "denied"}[expect]
    results.append(ok)
    print(f"{'ok  ' if ok else 'FAIL'} {label:<58} expected {expect:<5} got {outcome}"
          + (f"\n       {detail}" if not ok and detail else ""))


def main() -> None:
    w = client()
    owner = Warehouse(w)
    schemas = [r[0] for r in owner.run(f"show schemas in {CATALOG}") if r[0] in PROBE]
    owner.close()
    for role, allowed in ROLES.items():
        print(f"\n{role} (service principal lakehouse-{role})")
        client_id, secret = new_secret(w, role)
        conn = connect_as(w, owner.http_path, client_id, secret)
        for schema in schemas:
            expect = "allow" if schema in allowed else "deny"
            check(f"{role} reads {schema}", conn, PROBE[schema].format(c=CATALOG), expect)
        check(f"{role} cannot create a table in {allowed[0]}", conn,
              f"create table {CATALOG}.{allowed[0]}.access_probe (x int)", "deny")
        if role == "bi":
            check("bi reads the metric view mv_order_items (GMV)", conn,
                  f"select measure(gmv) from {CATALOG}.metrics.mv_order_items", "allow")
        conn.close()
    passed = sum(results)
    print(f"\n{passed}/{len(results)} access checks passed.")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
