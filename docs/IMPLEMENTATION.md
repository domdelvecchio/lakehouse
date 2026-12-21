# Implementation notes

Companion to [PLAN.md](PLAN.md). PLAN.md says what the lab is for; this file records how it is built and the decisions taken along the way. Phases 1 to 3 are agreed in detail; phases 4 to 8 are revisited when we reach them.

## Decisions

| Topic | Decision | Why |
| --- | --- | --- |
| Repository | This folder is the root; local Git only, no remote for now | Nothing needs CI yet. Adding a remote later is one command |
| Task runner | [`just`](https://just.systems) (installed with `uv tool install rust-just`), recipes in PowerShell | Works on Windows without `make` or a POSIX shell on the PATH |
| Python on the host | Not required. Spark, Trino, DuckDB and checks run in containers; `uv` for anything on the host | Keeps the host clean |
| Versions | All pinned in [compose/versions.env](../compose/versions.env) | One place to upgrade |
| Secrets | `.env` (git-ignored), created by `just init` with random values from `.env.example` | No secret in the repo |
| Spark | 4.1 with Iceberg 1.12.0 | Newest Spark line with an Iceberg runtime |
| Access control (phase 3) | Polaris enforces data access. Trino gets one catalog per role, each with its own Polaris principal; Trino only maps users to catalogs | One policy covers every engine, including DuckDB and Spark |
| DuckDB | Second read engine from phase 1, through the same Polaris catalog. Read-mostly; Spark and dbt-trino write | Proves compute is swappable; DuckDB is in-process, not a shared server |

## Phase 1: foundations

Services (`core` profile): `storage` (SeaweedFS), `catalog-db` (Postgres), `polaris-bootstrap` (one-shot realm bootstrap), `polaris`, `polaris-setup` (one-shot: catalog, grants, namespaces), `spark`, `trino`, `tools` (DuckDB + Trino client).

Commands: `just up`, `just smoke`, `just scope-check`, `just sts-check`, `just down`, `just nuke` (deletes data), `just trino`, `just spark-sql`, `just mem`.

### Credential vending

Engines hold no storage keys. When an engine loads a table, Polaris calls `AssumeRole` on SeaweedFS's STS for the `LakeData` role, with a session policy limited to that table's location, and returns the temporary keys, the storage endpoint, path style and region with the table.

How it is wired:

- SeaweedFS ([compose/storage/entrypoint.sh](../compose/storage/entrypoint.sh)) runs with an IAM file: STS settings, a `LakeData` role with full access to the lake bucket, and a trust policy that lets only the `lab-admin` identity assume it. `lab-admin` is the static identity Polaris uses to write table metadata and to call STS; only Polaris has its keys.
- The Polaris catalog ([compose/polaris/setup.sh](../compose/polaris/setup.sh)) sets `roleArn` and `stsEndpoint`. An existing catalog is not changed by setup; `just nuke` recreates it.
- Spark sends `X-Iceberg-Access-Delegation: vended-credentials`; DuckDB attaches with `ACCESS_DELEGATION_MODE 'vended_credentials'`. Both take everything else from Polaris.
- **Trino 484 uses the vended keys but not the vended endpoint, path style or region**, so its catalog file sets those three (no keys). Without them it sends requests to AWS S3.

Checks:

- `just sts-check`: SeaweedFS STS round trip, including that a session policy scoped to one prefix denies writes elsewhere.
- `just scope-check`: the keys Polaris vends for `bronze.smoke` can list that table, but cannot write to `lake/silver` or list the bucket root.

Phase 3 builds on this: each Polaris principal gets credentials only for the tables its role can load.

### Findings

- Polaris 1.9.1 connects with `currentSchema=POLARIS_SCHEMA` but does not create the schema; [compose/catalog-db/init.sql](../compose/catalog-db/init.sql) creates it when the database volume is first initialised.
- The bootstrap is safe to re-run: on later `just up` it reports the realm as already bootstrapped and skips.
- Memory, measured: about 1.5 GB idle for `core` (Trino 1 GB, Polaris 0.4 GB, the rest small); Spark adds 2 to 3 GB while a job runs. Container limits are set per service in the Compose file.

### Exit check

`just smoke`: Spark writes `bronze.smoke` (100 rows, a fresh run id), then Trino and DuckDB both read it through Polaris and must return the same count, run id and checksum. Spark and DuckDB are configured with the catalog URL and catalog login only; Trino additionally with the storage endpoint. Passed on a clean rebuild on 2026-12-21.

## Phase 2: ingestion and medallion layers

- `ingest/download.py`: Kaggle download to `data/raw/` with checksums.
- `ingest/load_bronze.py`: CSVs to `bronze.*` as-is, plus `_ingested_at`.
- `dbt/` (dbt-trino): silver (typed, deduplicated, translated categories) and flat gold tables (`dim_customer` keyed on `customer_unique_id`, `dim_seller`, `dim_product`, `dim_geography`, `fct_orders`, `fct_order_items`, `fct_payments`, `fct_daily_sales`) with tests.
- The AI question set and gold answers are written and frozen here, before metrics and ontology exist.

## Phase 3: governance and discovery

- Polaris principals and roles: `engineer` (all namespaces), `analyst` (silver and gold).
- Trino: `lake_engineer` and `lake_analyst` catalogs, password login, and a catalog-level rule mapping users to catalogs.
- OpenMetadata in the `governance` profile, ingesting Trino and dbt artifacts. CSV-to-bronze lineage is added manually.
- Exit: the analyst is refused on `bronze` from both Trino and DuckDB; lineage shows bronze to gold.

## Open items for later phases

- Phase 4: Superset cannot read MetricFlow directly; plan is metric views generated from MetricFlow SQL. Check the Ossie converter and MetricFlow's Trino support.
- Phase 6: who writes and approves the question set; which model runs first.
