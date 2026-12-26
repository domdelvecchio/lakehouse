"""Connections to the lake, as a named identity. Used by the check scripts in the tools container.

Polaris principals (engineer, analyst, bi) log in with the credentials polaris-setup saved
to /run/polaris-creds. Trino users (engineer, analyst, superset, ontop, ai) log in over HTTPS with the
passwords from .env, trusting the lab's self-signed certificate.
"""
import os
from pathlib import Path

import duckdb
import trino

POLARIS_URI = os.environ["POLARIS_URI"]
LAKE_CATALOG = os.environ["LAKE_CATALOG"]
TRINO_CERT = "/run/trino-auth/trino.crt"
TRINO_CATALOG = {"engineer": "lake_engineer", "analyst": "lake_analyst", "superset": "lake_bi", "ontop": "lake_analyst",
                 "ai": "lake_ai"}


def polaris_credentials(principal: str) -> tuple[str, str]:
    values = dict(
        line.split("=", 1)
        for line in Path(f"/run/polaris-creds/{principal}.env").read_text().splitlines()
        if "=" in line
    )
    return values["POLARIS_CLIENT_ID"], values["POLARIS_CLIENT_SECRET"]


def duckdb_lake(principal: str) -> duckdb.DuckDBPyConnection:
    """DuckDB with the Polaris catalog attached as `lake`, acting as `principal`."""
    client_id, secret = polaris_credentials(principal)
    con = duckdb.connect()
    con.execute("LOAD iceberg; LOAD httpfs;")
    con.execute(f"""CREATE SECRET lake_catalog (TYPE iceberg,
        CLIENT_ID '{client_id}', CLIENT_SECRET '{secret}',
        OAUTH2_SERVER_URI '{POLARIS_URI}/v1/oauth/tokens', OAUTH2_SCOPE 'PRINCIPAL_ROLE:ALL')""")
    con.execute(f"""ATTACH '{LAKE_CATALOG}' AS lake (TYPE iceberg, SECRET lake_catalog,
        ENDPOINT '{POLARIS_URI}', ACCESS_DELEGATION_MODE 'vended_credentials')""")
    return con


def trino_cursor(user: str, catalog: str | None = None, password: str | None = None):
    """Trino cursor logged in as `user` (password from .env unless given)."""
    if password is None:
        password = os.environ[f"TRINO_{user.upper()}_PASSWORD"]
    conn = trino.dbapi.connect(
        host="trino", port=8443, http_scheme="https", verify=TRINO_CERT,
        user=user, auth=trino.auth.BasicAuthentication(user, password),
        catalog=catalog or TRINO_CATALOG.get(user, "lake_engineer"),
    )
    return conn.cursor()
