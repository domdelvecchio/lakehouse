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

Commands: `just up`, `just smoke`, `just down`, `just nuke` (deletes data), `just trino`, `just spark-sql`, `just mem`.

### Credential vending

With vending, Polaris hands each engine short-lived S3 credentials scoped to the table, so engines need only the catalog URL. That needs an STS API on the object store. The phase 1 baseline runs **without vending** (`stsUnavailable: true` in the catalog): each engine is configured with the catalog URL plus the S3 endpoint and keys. The exit check is relaxed to match: no shared configuration except the catalog URL and the storage endpoint.

Whether SeaweedFS's STS works with Polaris is tested separately; if it does, the catalog switches to vending and the engines drop their S3 keys. First probe (2026-12-21): SeaweedFS 4.59 implements `AssumeRole` and refuses it only because no IAM role is configured, so vending looks feasible with an IAM/STS config for SeaweedFS.

### Findings

- Polaris 1.9.1 connects with `currentSchema=POLARIS_SCHEMA` but does not create the schema; [compose/catalog-db/init.sql](../compose/catalog-db/init.sql) creates it when the database volume is first initialised.
- The bootstrap is safe to re-run: on later `just up` it reports the realm as already bootstrapped and skips.
- Memory, measured: about 1.5 GB idle for `core` (Trino 1 GB, Polaris 0.4 GB, the rest small); Spark adds 2 to 3 GB while a job runs. Container limits are set per service in the Compose file.

### Exit check

`just smoke`: Spark writes `bronze.smoke` (100 rows, a fresh run id), then Trino and DuckDB both read it through Polaris and must return the same count, run id and checksum.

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
