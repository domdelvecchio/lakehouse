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
| Gold layer content | **Facts only.** No `revenue`, `is_late` or `is_repeat_customer` columns; amounts are kept separate under explicit names | These three definitions are the semantic traps the lab tests. They are defined in the metrics layer and the ontology, so the AI experiment can show whether those layers help. Pre-computed in gold, they would give the raw condition the answers (see phase 2) |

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

Commands: `just download`, `just load`, `just dbt build`, `just reconcile`, or all four with `just pipeline` (about 1 minute).

- [ingest/download.py](../ingest/download.py): Kaggle download (token `KAGGLE_API_TOKEN` in `.env`) to `data/raw/olist/`. The first run recorded SHA-256 checksums in [ingest/olist_manifest.json](../ingest/olist_manifest.json); later runs verify against it and skip the download when files match.
- [ingest/load_bronze.py](../ingest/load_bronze.py): Spark loads the 9 CSVs to `bronze.*`, every column as text, plus `_source_file` and `_ingested_at`. Each file is also counted with Python's `csv` module and the load fails on any difference (review comments contain line breaks).
- [dbt/](../dbt/) (dbt-trino, in the tools container): seeds (`brazil_states`, `category_translation_additions`), silver (typed, renamed, one row per key, geolocation reduced to one row per zip prefix), gold (flat).
- Gold: `dim_customer` (one row per `customer_unique_id`), `dim_seller`, `dim_product`, `dim_geography` (state to region), `fct_orders`, `fct_order_items`, `fct_payments`, `fct_order_reviews`, `fct_daily_sales`.
- 92 dbt checks: keys, relationships, accepted values, review score 1 to 5, row counts equal to bronze. One deliberate warning: 8 orders are `delivered` with no delivery date.
- [scripts/checks/gold_reconcile.py](../scripts/checks/gold_reconcile.py): DuckDB reads gold, Trino computes the same totals from bronze; they must be equal.

### Gold holds facts, not definitions

Gold keeps timestamps, statuses and amounts under explicit names (`item_price_total`, `freight_total`, `payment_total`, and `_delivered` variants in the daily fact). It deliberately has no `revenue`, `is_late` or `is_repeat_customer`.

This is on purpose, and it is what makes the AI experiment meaningful. Each of the three is a semantic trap:

- **Revenue** could be item prices, prices plus freight, or payments; and only delivered orders count as sales.
- **Late delivery** means delivered after the estimated date, a comparison of two timestamps, not a status.
- **Repeat customer** must count people (`customer_unique_id`), not `customer_id`, which is issued per order.

The definitions are written once, in the metrics layer (phase 4) and the ontology (phase 5). With only gold, a model has to work them out from column names and gets them wrong in predictable ways; with the semantic layers it can read them. Pre-computing them in gold would give condition A (raw) the answers and erase the difference the lab sets out to measure.

### Data findings

| Finding | Handling |
| --- | --- |
| 99,441 `customer_id` but 96,096 people (`customer_unique_id`) | `dim_customer` is keyed on the person |
| `review_id` repeats (814); `(review_id, order_id)` is unique; 547 orders have several reviews | Pair is the key; `fct_orders.review_score_avg` |
| 775 orders without items, 1 without payment | Kept, amounts 0 |
| 260 orders where payments differ from items + freight | Amounts kept separate |
| 2 categories without English name; 610 products without category | Seed adds the 2 names |
| Zip prefixes have leading zeros | Text, never numbers |
| Geolocation: 1M rows for 19k prefixes, damaged city names | One row per prefix, averaged coordinates, no city |
| 8 delivered orders without delivery date | dbt warning |
| Translation CSV starts with a byte-order mark | Stripped in the loader |

Reference totals (all orders): items 13,591,643.70; freight 2,251,909.54; payments 16,008,872.12.

### Platform findings

- Trino drops Iceberg tables with purge; Polaris refuses that unless the catalog sets `polaris.config.drop-with-purge.enabled`. Set in [compose/polaris/setup.sh](../compose/polaris/setup.sh), which now re-applies catalog properties to an existing catalog.
- dbt models use `on_table_exists: replace` (`CREATE OR REPLACE TABLE`); only seeds drop tables.

### Still open in phase 2

- Undecided: whether the AI question set and its answers are written and frozen before the metrics and ontology exist (as PLAN.md proposes), and who writes them. To revisit before phase 4.

## Phase 3: governance and discovery

- Polaris principals and roles: `engineer` (all namespaces), `analyst` (silver and gold).
- Trino: `lake_engineer` and `lake_analyst` catalogs, password login, and a catalog-level rule mapping users to catalogs.
- OpenMetadata in the `governance` profile, ingesting Trino and dbt artifacts. CSV-to-bronze lineage is added manually.
- Exit: the analyst is refused on `bronze` from both Trino and DuckDB; lineage shows bronze to gold.

## Open items for later phases

- Phase 4: Superset cannot read MetricFlow directly; plan is metric views generated from MetricFlow SQL. Check the Ossie converter and MetricFlow's Trino support.
- Phase 6: who writes and approves the question set; which model runs first.
