"""Phase 1 smoke test, step 2: Trino and DuckDB read the Spark table through Polaris.

Each engine is configured only with the catalog URL, its catalog credentials and,
because credential vending is off, the S3 endpoint and keys.

Usage: python scripts/smoke/read_check.py <run_id>
"""
import os
import sys

import duckdb
import trino

EXPECTED_ROWS = 100
run_id = sys.argv[1]
env = os.environ
query = "SELECT count(*), min(run_id), max(run_id), sum(id) FROM {t}"
expected = (EXPECTED_ROWS, run_id, run_id, EXPECTED_ROWS * (EXPECTED_ROWS + 1) // 2)


def read_trino():
    conn = trino.dbapi.connect(host="trino", port=8080, user="smoke", catalog="lake")
    cur = conn.cursor()
    cur.execute(query.format(t="lake.bronze.smoke"))
    return tuple(cur.fetchone())


def read_duckdb():
    con = duckdb.connect()
    con.execute("LOAD iceberg; LOAD httpfs;")
    endpoint = env["S3_ENDPOINT"].removeprefix("http://")
    con.execute(f"""
        CREATE SECRET lake_s3 (
            TYPE s3, KEY_ID '{env["S3_ACCESS_KEY"]}', SECRET '{env["S3_SECRET_KEY"]}',
            ENDPOINT '{endpoint}', URL_STYLE 'path', USE_SSL false, REGION '{env["S3_REGION"]}'
        )""")
    con.execute(f"""
        CREATE SECRET lake_catalog (
            TYPE iceberg,
            CLIENT_ID '{env["POLARIS_CLIENT_ID"]}', CLIENT_SECRET '{env["POLARIS_CLIENT_SECRET"]}',
            OAUTH2_SERVER_URI '{env["POLARIS_URI"]}/v1/oauth/tokens',
            OAUTH2_SCOPE 'PRINCIPAL_ROLE:ALL'
        )""")
    con.execute(f"""
        ATTACH '{env["LAKE_CATALOG"]}' AS lake (
            TYPE iceberg, SECRET lake_catalog, ENDPOINT '{env["POLARIS_URI"]}',
            ACCESS_DELEGATION_MODE 'none'
        )""")
    return tuple(con.execute(query.format(t="lake.bronze.smoke")).fetchone())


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
