"""Phase 7 day-one check: what Databricks Free Edition allows, tested, not assumed (just databricks-day-one).

Each check decides a path in the port (see docs/IMPLEMENTATION.md, phase 7):
  1. token login from the laptop        -> dbt, MetricFlow, Ontop and checks run from the tools container
  2. SQL on the serverless warehouse     -> the warehouse dbt and the checks will use
  3. creating a catalog                  -> a `lakehouse` catalog, or schemas in the default catalog
  4. managed Iceberg table               -> Iceberg, or Delta (PLAN.md's fallback)
  5. metric view                         -> Unity Catalog metric views next to MetricFlow, or MetricFlow only
  6. volume and file upload              -> the Olist CSVs uploaded by the CLI/SDK
  7. Git folder from the public GitHub repo -> work from a Git folder, or deploy files from the laptop

Everything is created in a throwaway schema (lakehouse_day_one) and dropped at the end, except
the Git folder (kept for later steps) and a catalog created by check 3 (dropped).
Needs DATABRICKS_HOST and DATABRICKS_TOKEN in .env.
"""
import io
import os
import sys
import traceback

from databricks import sql
from databricks.sdk import WorkspaceClient

REPO_URL = "https://github.com/domdelvecchio/lakehouse.git"
SCHEMA = "lakehouse_day_one"
results = []


def check(name, fn):
    try:
        detail = fn()
        results.append((name, True, detail or ""))
        print(f"ok   {name}: {detail or ''}")
    except Exception as exc:  # noqa: BLE001 - every failure is a finding
        msg = " ".join(str(exc).split())[:300]
        results.append((name, False, msg))
        print(f"FAIL {name}: {msg}")
        if os.environ.get("DAY_ONE_DEBUG"):
            traceback.print_exc()


def main() -> None:
    host, token = os.environ.get("DATABRICKS_HOST", ""), os.environ.get("DATABRICKS_TOKEN", "")
    if not host or not token:
        sys.exit("DATABRICKS_HOST and DATABRICKS_TOKEN must be set in .env")
    w = WorkspaceClient(host=host, token=token)
    state = {}

    def login():
        me = w.current_user.me()
        state["user"] = me.user_name
        return f"signed in as a workspace user ({len(me.groups or [])} groups)"
    check("1 token login", login)
    if "user" not in state:
        sys.exit("Cannot continue without a login.")

    def warehouse():
        whs = list(w.warehouses.list())
        if not whs:
            raise RuntimeError("no SQL warehouse")
        wh = whs[0]
        state["http_path"] = f"/sql/1.0/warehouses/{wh.id}"
        conn = sql.connect(server_hostname=host.removeprefix("https://").rstrip("/"),
                           http_path=state["http_path"], access_token=token)
        state["conn"] = conn
        cur = conn.cursor()
        cur.execute("select current_version().dbsql_version, current_catalog()")
        version, catalog = cur.fetchone()
        state["catalog"] = catalog
        return f"warehouse '{wh.name}' ({wh.cluster_size}, serverless={wh.enable_serverless_compute}), DBSQL {version}, default catalog '{catalog}'"
    check("2 SQL on the warehouse", warehouse)
    if "conn" not in state:
        sys.exit("Cannot continue without SQL access.")

    def run(stmt):
        cur = state["conn"].cursor()
        cur.execute(stmt)
        try:
            return cur.fetchall()
        except Exception:  # noqa: BLE001 - statements without a result set
            return None

    def catalog():
        run("create catalog if not exists lakehouse_day_one_probe")
        run("drop catalog if exists lakehouse_day_one_probe cascade")
        return "can create catalogs: a `lakehouse` catalog is possible"
    check("3 create a catalog", catalog)

    cat = state["catalog"]
    fq = f"`{cat}`.{SCHEMA}"
    run(f"drop schema if exists {fq} cascade")
    run(f"create schema {fq}")

    def iceberg():
        run(f"create table {fq}.ice (k string, v int) using iceberg")
        run(f"insert into {fq}.ice values ('a', 1), ('b', 2), ('a', 3)")
        rows = run(f"select k, sum(v) from {fq}.ice group by k order by k")
        fmt = [r for r in run(f"describe extended {fq}.ice") if str(r[0]).strip().lower() == "provider"]
        return f"managed Iceberg table works, provider={fmt[0][1] if fmt else '?'}, rows={[tuple(r) for r in rows]}"
    check("4 managed Iceberg table", iceberg)

    def delta():
        run(f"create table {fq}.dl (k string, v int)")
        run(f"insert into {fq}.dl values ('a', 1), ('b', 2), ('a', 3)")
        return "Delta table works (fallback available)"
    check("4b Delta table", delta)

    def metric_view():
        source = f"{fq}.ice" if results[3][1] else f"{fq}.dl"
        for version in ("1.1", "0.1"):
            try:
                run(f"""create or replace view {fq}.mv with metrics language yaml as $$
version: {version}
source: "{source}"
dimensions:
  - name: k
    expr: k
measures:
  - name: total_v
    expr: SUM(v)
$$""")
                rows = run(f"select k, measure(total_v) from {fq}.mv group by k order by k")
                return f"metric view (YAML version {version}) works: {[tuple(r) for r in rows]}"
            except Exception as exc:  # noqa: BLE001
                last = exc
        raise last
    check("5 metric view", metric_view)

    def volume():
        run(f"create volume {fq}.files")
        path = f"/Volumes/{cat}/{SCHEMA}/files/probe.csv"
        w.files.upload(path, io.BytesIO(b"k,v\na,1\nb,2\n"), overwrite=True)
        rows = run(f"select count(*) from read_files('{path}', format => 'csv', header => true)")
        return f"upload to a volume and read_files work ({rows[0][0]} rows read back)"
    check("6 volume and file upload", volume)

    def git_folder():
        path = f"/Workspace/Users/{state['user']}/lakehouse"
        existing = [r for r in w.repos.list(path_prefix=path)]
        if existing:
            w.repos.update(existing[0].id, branch="main")
            return f"Git folder already present, pulled main (commit {existing[0].head_commit_id[:7]})"
        repo = w.repos.create(url=REPO_URL, provider="gitHub", path=path)
        return f"cloned the public repo into a Git folder (branch {repo.branch}, commit {repo.head_commit_id[:7]})"
    check("7 Git folder from GitHub", git_folder)

    run(f"drop schema if exists {fq} cascade")
    state["conn"].close()
    passed = sum(ok for _, ok, _ in results)
    print(f"\n{passed}/{len(results)} checks passed. Throwaway schema dropped.")


if __name__ == "__main__":
    main()
