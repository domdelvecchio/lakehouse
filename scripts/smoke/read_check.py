"""Phase 1 smoke test, step 2: Trino and DuckDB read the Spark table through Polaris.

Both act as the engineer. Each engine is configured with the catalog URL and its
catalog login only (Trino also with the storage endpoint, see lake_engineer.properties);
Polaris vends short-lived S3 credentials per table.

Usage: python scripts/smoke/read_check.py <run_id>
"""
import sys

from lab import duckdb_lake, trino_cursor

EXPECTED_ROWS = 100
run_id = sys.argv[1]
query = "SELECT count(*), min(run_id), max(run_id), sum(id) FROM {t}"
expected = (EXPECTED_ROWS, run_id, run_id, EXPECTED_ROWS * (EXPECTED_ROWS + 1) // 2)


def read_trino():
    cur = trino_cursor("engineer")
    cur.execute(query.format(t="lake_engineer.bronze.smoke"))
    return tuple(cur.fetchone())


def read_duckdb():
    return tuple(duckdb_lake("engineer").execute(query.format(t="lake.bronze.smoke")).fetchone())


failed = False
for name, reader in (("trino", read_trino), ("duckdb", read_duckdb)):
    try:
        got = reader()
    except Exception as exc:  # report every engine, then fail
        print(f"[{name}] FAIL: {exc}")
        failed = True
        continue
    ok = got == expected
    failed |= not ok
    print(f"[{name}] {'ok  ' if ok else 'FAIL'} count={got[0]} run_id={got[1]} sum(id)={got[3]}")

if failed:
    print(f"Smoke test FAILED (expected {expected})")
    sys.exit(1)
print("Smoke test passed: Spark wrote, Trino and DuckDB read, through one Polaris catalog.")
