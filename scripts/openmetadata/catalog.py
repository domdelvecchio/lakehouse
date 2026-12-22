"""Fills OpenMetadata with the lake's metadata and lineage, without Airflow.

1. Logs in as admin. On first run, replaces the default password (admin) with
   OM_ADMIN_PASSWORD from .env.
2. Trino metadata: schemas bronze, silver, gold, semantic, metrics of the lake_engineer catalog, as the
   read-only Trino user "openmetadata". Service name: lakehouse_trino.
3. dbt: descriptions, tests and lineage bronze -> silver -> gold from dbt's artifacts
   (just catalog runs `dbt docs generate` first).
4. Raw files: each Olist CSV as a container in the olist_raw_files storage service, with
   lineage CSV -> bronze table through the lakehouse_spark.load_bronze pipeline.
5. Prints the upstream lineage of gold.fct_orders down to the CSV files.

Runs in the om-ingest container: just catalog
"""
import base64
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import requests
import yaml

sys.path.insert(0, "/work/ingest")
from olist_tables import TABLES  # noqa: E402

OM = "http://openmetadata:8585/api"
ADMIN = "admin@open-metadata.org"
SERVICE = "lakehouse_trino"
DATABASE = "lake_engineer"
STORAGE_SERVICE = "olist_raw_files"
PIPELINE_SERVICE, PIPELINE = "lakehouse_spark", "load_bronze"
DBT_TARGET = Path("/work/dbt-target")


def login(password: str) -> str | None:
    r = requests.post(f"{OM}/v1/users/login", json={
        "email": ADMIN, "password": base64.b64encode(password.encode()).decode()})
    return r.json()["accessToken"] if r.ok else None


def admin_token() -> str:
    wanted = os.environ["OM_ADMIN_PASSWORD"]
    token = login(wanted)
    if token:
        return token
    token = login("admin")
    if not token:
        sys.exit("Cannot log in to OpenMetadata as admin with OM_ADMIN_PASSWORD or the default password.")
    r = requests.put(f"{OM}/v1/users/changePassword", headers={"Authorization": f"Bearer {token}"}, json={
        "username": "admin", "oldPassword": "admin", "newPassword": wanted,
        "confirmPassword": wanted, "requestType": "SELF"})
    if not r.ok:
        sys.exit(f"Could not replace the default admin password: {r.status_code} {r.text[:300]}")
    print("Replaced the default OpenMetadata admin password with OM_ADMIN_PASSWORD.")
    return login(wanted)


class Api:
    def __init__(self, token: str):
        self.h = {"Authorization": f"Bearer {token}"}

    def get(self, path, **params):
        r = requests.get(f"{OM}{path}", headers=self.h, params=params)
        r.raise_for_status()
        return r.json()

    def put(self, path, body):
        r = requests.put(f"{OM}{path}", headers=self.h, json=body)
        if not r.ok:
            sys.exit(f"PUT {path} failed: {r.status_code} {r.text[:400]}")
        return r.json() if r.text else {}


def run_workflow(name: str, config: dict) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
        yaml.safe_dump(config, f)
    print(f"\n== {name}")
    result = subprocess.run(["metadata", "ingest", "-c", f.name], capture_output=True, text=True)
    os.unlink(f.name)
    # The CLI prints a summary table at the end; keep the output short.
    tail = (result.stdout + result.stderr).strip().splitlines()[-25:]
    print("\n".join(tail))
    if result.returncode != 0:
        sys.exit(f"{name} failed (exit {result.returncode})")


def server_config(jwt: str) -> dict:
    return {"loggerLevel": "WARN", "openMetadataServerConfig": {
        "hostPort": OM, "authProvider": "openmetadata", "securityConfig": {"jwtToken": jwt}}}


api = Api(admin_token())
bot = api.get("/v1/bots/name/ingestion-bot")
jwt = api.get(f"/v1/users/auth-mechanism/{bot['botUser']['id']}")["config"]["JWTToken"]

# 2. Trino metadata
run_workflow("Trino metadata (lake_engineer: bronze, silver, gold, semantic, metrics)", {
    "source": {
        "type": "trino",
        "serviceName": SERVICE,
        "serviceConnection": {"config": {
            "type": "Trino",
            "hostPort": "trino:8443",
            "username": "openmetadata",
            "authType": {"password": os.environ["TRINO_OPENMETADATA_PASSWORD"]},
            "catalog": DATABASE,
            "connectionArguments": {"http_scheme": "https", "verify": "/run/trino-auth/trino.crt"},
        }},
        "sourceConfig": {"config": {
            "type": "DatabaseMetadata",
            "schemaFilterPattern": {"includes": ["^bronze$", "^silver$", "^gold$", "^semantic$", "^metrics$"]},
            "includeViews": False,
        }},
    },
    "sink": {"type": "metadata-rest", "config": {}},
    "workflowConfig": server_config(jwt),
})

# 3. dbt artifacts
missing = [f for f in ("manifest.json", "catalog.json", "run_results.json") if not (DBT_TARGET / f).exists()]
if missing:
    sys.exit(f"dbt artifacts missing in dbt/target: {missing}. Run `just dbt build` and `just dbt docs generate`.")
run_workflow("dbt (descriptions, tests, lineage bronze -> silver -> gold)", {
    "source": {
        "type": "dbt",
        "serviceName": SERVICE,
        "sourceConfig": {"config": {
            "type": "DBT",
            "dbtConfigSource": {
                "dbtConfigType": "local",
                "dbtManifestFilePath": str(DBT_TARGET / "manifest.json"),
                "dbtCatalogFilePath": str(DBT_TARGET / "catalog.json"),
                "dbtRunResultsFilePath": str(DBT_TARGET / "run_results.json"),
            },
            "dbtUpdateDescriptions": True,
            "includeTags": True,
        }},
    },
    "sink": {"type": "metadata-rest", "config": {}},
    "workflowConfig": server_config(jwt),
})

# 4. Raw files and the Spark load, with lineage CSV -> bronze
print("\n== Raw-file lineage (Olist CSV -> bronze, via lakehouse_spark.load_bronze)")
api.put("/v1/services/storageServices", {
    "name": STORAGE_SERVICE, "serviceType": "CustomStorage",
    "description": "Olist CSV files downloaded from Kaggle into data/raw/olist (checksums in ingest/olist_manifest.json).",
    "connection": {"config": {"type": "CustomStorage"}}})
api.put("/v1/services/pipelineServices", {
    "name": PIPELINE_SERVICE, "serviceType": "CustomPipeline",
    "description": "Spark jobs of the lab (run with just).",
    "connection": {"config": {"type": "CustomPipeline"}}})
pipeline = api.put("/v1/pipelines", {
    "name": PIPELINE, "service": PIPELINE_SERVICE,
    "description": "ingest/load_bronze.py: loads each Olist CSV into a bronze Iceberg table as text (`just load`)."})

for csv_name, table in TABLES.items():
    container = api.put("/v1/containers", {
        "name": csv_name.removesuffix(".csv"), "displayName": csv_name, "service": STORAGE_SERVICE,
        "fullPath": f"data/raw/olist/{csv_name}", "fileFormats": ["csv"],
        "description": f"Raw Olist file {csv_name}, loaded as-is into bronze.{table}."})
    target = api.get(f"/v1/tables/name/{SERVICE}.{DATABASE}.bronze.{table}")
    api.put("/v1/lineage", {"edge": {
        "fromEntity": {"id": container["id"], "type": "container"},
        "toEntity": {"id": target["id"], "type": "table"},
        "lineageDetails": {"pipeline": {"id": pipeline["id"], "type": "pipeline"},
                           "description": "Loaded by ingest/load_bronze.py"}}})
    print(f"  {csv_name:<42} -> bronze.{table}")

# 5. Show the result: tables per schema, and one gold table's lineage down to the files.
tables = api.get("/v1/tables", database=f"{SERVICE}.{DATABASE}", limit=200)["data"]
by_schema = {}
for t in tables:
    by_schema.setdefault(t["databaseSchema"]["name"], []).append(t["name"])
print("\n== Catalogued tables")
for schema in ("bronze", "silver", "gold", "semantic", "metrics"):
    print(f"  {schema:<7} {len(by_schema.get(schema, [])):>2} tables")

fqn = f"{SERVICE}.{DATABASE}.gold.fct_orders"
# gold <- silver <- bronze <- CSV is 3 hops, the most the lineage API returns in one call.
lineage = api.get(f"/v1/lineage/table/name/{fqn}", upstreamDepth=3, downstreamDepth=0)
names = {n["id"]: n.get("fullyQualifiedName", n["name"]) for n in lineage.get("nodes", [])}
names[lineage["entity"]["id"]] = fqn
kinds = {n["id"]: n.get("type") or n.get("entityType", "") for n in lineage.get("nodes", [])}
print(f"\n== Upstream lineage of gold.fct_orders: {len(lineage.get('nodes', []))} entities")
for e in lineage.get("upstreamEdges", []):
    print(f"  {names.get(e['fromEntity'], e['fromEntity'])}  ->  {names.get(e['toEntity'], e['toEntity'])}")
containers = [n for n in lineage.get("nodes", []) if STORAGE_SERVICE in n.get("fullyQualifiedName", "")]
if not containers:
    sys.exit("FAIL: lineage of gold.fct_orders does not reach the raw CSV files.")
print(f"\nok   gold.fct_orders traces back to {len(containers)} raw CSV files.")
