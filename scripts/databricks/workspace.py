"""Shared Databricks access for the phase 7 scripts: the workspace client and SQL on the warehouse.

Needs DATABRICKS_HOST and DATABRICKS_TOKEN in .env. Free Edition has one SQL warehouse; the
first one listed is used.
"""
import os
import sys

from databricks import sql
from databricks.sdk import WorkspaceClient

CATALOG = os.environ.get("DATABRICKS_CATALOG", "lakehouse")


def client() -> WorkspaceClient:
    host, token = os.environ.get("DATABRICKS_HOST", ""), os.environ.get("DATABRICKS_TOKEN", "")
    if not host or not token:
        sys.exit("DATABRICKS_HOST and DATABRICKS_TOKEN must be set in .env (then `just up`).")
    return WorkspaceClient(host=host, token=token)


class Warehouse:
    """SQL on the workspace's SQL warehouse."""

    def __init__(self, w: WorkspaceClient):
        whs = list(w.warehouses.list())
        if not whs:
            sys.exit("No SQL warehouse in the workspace.")
        self.http_path = f"/sql/1.0/warehouses/{whs[0].id}"
        self.conn = sql.connect(server_hostname=w.config.host.removeprefix("https://").rstrip("/"),
                                http_path=self.http_path, access_token=w.config.token)

    def run(self, stmt: str):
        with self.conn.cursor() as cur:
            cur.execute(stmt)
            return cur.fetchall() if cur.description else None

    def close(self) -> None:
        self.conn.close()
