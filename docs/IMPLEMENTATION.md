# Implementation notes

Companion to [PLAN.md](PLAN.md). PLAN.md says what the lab is for; this file records how it is built and the decisions taken along the way. [REPORT.md](REPORT.md) describes the whole lab for a reader who reads nothing else, with diagrams and screenshots (`just report-screenshots` captures OpenMetadata, Superset and Ontop with headless Chromium, the `report` profile). Phases 1 to 5 are built. Phase 6's harness is built and its runs are pending. Phases 7 and 8 are planned in detail when we reach them.

## Decisions

| Topic | Decision | Why |
| --- | --- | --- |
| Repository | This folder is the root; local Git only, no remote for now. Revisit at phase 7 | Every check needs the running stack, so hosted CI would add little. Databricks Git folders (phase 7) clone from a Git provider, which is when a remote starts to matter |
| Task runner | [`just`](https://just.systems) (installed with `uv tool install rust-just`), recipes in PowerShell | Works on Windows without `make` or a POSIX shell on the PATH |
| Python on the host | Not required. Spark, Trino, DuckDB and checks run in containers; `uv` for anything on the host | Keeps the host clean |
| Versions | All pinned in [compose/versions.env](../compose/versions.env) | One place to upgrade |
| Secrets | `.env` (git-ignored), created by `just init` with random values from `.env.example` | No secret in the repo |
| Spark | 4.1 with Iceberg 1.12.0 | Newest Spark line with an Iceberg runtime |
| Access control (phase 3) | Polaris enforces data access. Trino gets one catalog per role (`lake_engineer`, `lake_analyst`), each with its own Polaris principal; Trino only maps users to catalogs. Trino logins over HTTPS | One policy covers every engine, including DuckDB and Spark |
| Business definitions | Agreed before phase 4 (see [Business definitions](#business-definitions)). Revenue is **GMV**: item prices of delivered orders | They decide what a correct answer is, so they are fixed before any AI run, not after |
| AI question set | Written by the project owner when the platform is in use, as a real user would. Not frozen in advance. The semantic layers are tagged in Git before the first run; any later change to them is a new tagged version with its own results | Mirrors real use. Tagging the layers, rather than freezing the questions, is what keeps the layers from being tuned to the test |
| OpenMetadata (phase 3) | Server without Airflow; ingestion on demand with the `metadata` CLI | Saves several GB of memory; ingestion is a step, like `dbt build` |
| DuckDB | Second read engine from phase 1, through the same Polaris catalog. Read-mostly; Spark and dbt-trino write | Proves compute is swappable; DuckDB is in-process, not a shared server |
| Gold layer content | **Facts only.** No `revenue`, `is_late` or `is_repeat_customer` columns; amounts are kept separate under explicit names | These three definitions are the semantic traps the lab tests. They are defined in the metrics layer and the ontology, so the AI experiment can show whether those layers help. Pre-computed in gold, they would give the raw condition the answers (see phase 2) |
| Metrics layer (phase 4) | MetricFlow semantic models and metrics in the dbt project. Helper models in a `semantic` namespace, not in gold. Only simple, ratio and derived metrics | Definitions live in one place. The metric types are the ones the Ossie export carries without loss |
| BI access (phase 4) | Superset reads only `metrics` tables, which are generated from MetricFlow SQL, through a `bi` principal that may read nothing else | Superset 6.1 cannot query MetricFlow (planned for 7.0). Generated tables keep the definitions in MetricFlow, and the BI tool cannot fall back to gold and re-derive them |
| Ossie export (phase 4) | `semantic/olist.ossie.yaml`, converted from MetricFlow's manifest by `just semantic` and committed | A versioned, vendor-neutral copy of the semantic model for the ontology and AI phases; Git shows how it changes |
| Ontology access (phase 5) | Ontop queries Trino as a read-only user `ontop` on `lake_analyst`: gold and `semantic`, not bronze | Same pattern as Superset; nothing new in Polaris |
| Definitions in the ontology (phase 5) | OWL 2 QL cannot say "after" or "more than one", so the mapping's SQL decides who is a `:Sale`, `:LateDelivery` or `:RepeatCustomer`, restating MetricFlow's rules; `rdfs:comment` states them in words. `ontology-check` compares SPARQL with the same reference values as `metrics-check`, so a drift fails. `metrics.ttl` is generated from the Ossie file | Two restatements of a rule, guarded by one set of reference values, instead of one layer reading the other |
| SHACL checks (phase 5) | No CI service: a Git pre-commit hook (`just hooks`) parses the files and runs the shape tests; `just ontology-check` validates real data | Fast checks where they cannot be forgotten, data checks with the stack |
| AI provider (phase 6) | OpenRouter through the OpenAI-compatible API (`openai` Python client). One strong model (Claude Sonnet 5.6) and one small open-weights model (Qwen3.6 27B), each pinned to one provider with fallbacks off | One client for both models, and for the local model in Ollama (gpt-oss 20B, added after the first run). Pinning the provider keeps repeats on the same weights and quantisation |
| AI question set size (phase 6) | 10 questions: about 4 traps, 3 metric, 3 entity/relationship. Each asked 3 times per condition | Enough to see a difference on the traps, few enough to write and check every gold answer by hand |
| AI data access (phase 6) | `run_sql` reads gold only, in every condition, as a new `ai` identity (Polaris principal `ai`, catalog role `lake_ai`, Trino catalog `lake_ai`). `query_metric` (B) and `run_sparql` (C) are extra tools on top | The conditions differ only in what the model is told and the extra tool, never in the data it can read. `ai` cannot read `semantic` or `metrics`, so condition A cannot find the answers precomputed |
| Gold column descriptions | Every gold column is described in dbt and published to dbt docs and OpenMetadata. `persist_docs` stays off on Trino, so descriptions are not written into the local Iceberg tables. On Databricks, gold writes them to Unity Catalog for Genie (phase 7) | A catalog that people can use on its own. Without table comments, nothing reaches Trino, so condition A of the AI experiment still sees names and types only (checked: the generated contexts did not change) |
| SHACL data (phase 5) | One purchase month (default 2017-11), fetched from Ontop with SPARQL CONSTRUCT, not the full graph | The full graph is 3.2 million triples, about 8 GB in pySHACL (measured on a 10% slice: 800 MB) |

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

### Business definitions

Agreed on 2026-12-22, before the metrics layer and the ontology are built. They are the reference for what a correct answer is in the AI experiment.

| Term | Definition | Reference value |
| --- | --- | --- |
| Sale | An order with status `delivered`. Other statuses are not sales | 96,478 delivered orders |
| Revenue (GMV) | Sum of item prices (`item_price`) of delivered orders; excludes freight and is not based on payments. Attributed to the order's purchase date | 13,221,498.11 |
| Revenue variants (named, never called just "revenue") | `gmv_plus_freight`: item prices + freight of delivered orders. `payments_delivered`: payment values of delivered orders | 15,419,773.75 / 15,422,461.77 |
| Late delivery | A delivered order whose delivery to the customer is after its estimated delivery date. Dates are compared, not timestamps | 6,534 late of 96,478 sales (6.77%) |
| Customer | A person, identified by `customer_unique_id`. `customer_id` is per order and does not identify a person | 96,096 people; 93,358 with a sale |
| Repeat customer | A person with more than one delivered order | 2,801 of 93,358 people with a sale (3.00%) |

The traps give clearly wrong numbers: comparing timestamps instead of dates gives 7,826 late deliveries, and counting repeat customers by `customer_id` gives 0. The 8 delivered orders without a delivery date are not counted as late.

### AI experiment approach

This replaces PLAN.md's "freeze the question set and gold answers before the first run". The project owner writes the questions when the platform is in use, as a real user would. Fairness comes from two rules instead: the business definitions above are fixed now, and the metrics and ontology are tagged in Git before the first AI run. If a run shows a gap and the layers are improved, that is a new tagged version, reported separately.

## Phase 3: governance and discovery

Commands: `just access-check`, `just up-gov` (core plus OpenMetadata), `just catalog` (fill OpenMetadata), `just trino` / `just trino analyst` (SQL shell as that user).

### Who can do what

| Identity | Where it is defined | Can |
| --- | --- | --- |
| Polaris `root` | `.env`, bootstrap | Only `polaris-setup` uses it |
| Polaris `engineer` (role `engineer_role` → `lake_engineer`) | [compose/polaris/setup.sh](../compose/polaris/setup.sh) | Manage everything in the `lake` catalog. Used by Spark, dbt, Trino's `lake_engineer` catalog, the checks |
| Polaris `analyst` (role `analyst_role` → `lake_analyst`) | same | List namespaces; read tables in `silver`, `gold`, `semantic` and `metrics` (phase 4). Nothing in `bronze`, no writes |
| Polaris `bi` (role `bi_role` → `lake_bi`, phase 4) | same | List namespaces; read tables in `metrics` only |
| Trino `engineer` | password in `.env` | Catalogs `lake_engineer`, `lake_analyst`, `lake_bi` |
| Trino `analyst` | password in `.env` | Catalog `lake_analyst`, read only |
| Trino `openmetadata` | password in `.env` | Catalog `lake_engineer`, read only (metadata ingestion) |
| Trino `superset` (phase 4) | password in `.env` | Catalog `lake_bi`, read only. Used by Superset |
| Trino `ontop` (phase 5) | password in `.env` | Catalog `lake_analyst`, read only. Used by Ontop |

Data access is decided once, in Polaris. Trino has only one rule of its own ([compose/trino/etc/rules.json](../compose/trino/etc/rules.json)): which Trino user may use which Trino catalog. Each Trino catalog logs in to Polaris as one principal, so the analyst's limits hold in Trino, in DuckDB and in any other engine. They also hold at the storage level: Polaris vends the analyst read-only credentials scoped to one table.

### How credentials flow

- Polaris generates each principal's client id and secret (its API does not accept a chosen client id). `polaris-setup` creates the principals once and saves their credentials to the `polaris-creds` volume as `engineer.env` and `analyst.env` (and `bi.env` since phase 4); engines read them at start. If a saved file is lost, setup resets that principal's credentials (feature `ENABLE_CREDENTIAL_RESET`).
- Trino accepts passwords only over HTTPS, and so do its Python client and dbt-trino. `trino-auth-init` creates a self-signed certificate (names `trino`, `localhost`) once and rewrites the bcrypt password file from `.env` on every start; both live in the `trino-auth` volume. Clients use port 8443 and trust that certificate. Plain HTTP (8080) stays on inside the network for Trino's internal traffic only.
- `just init` adds keys that are new in `.env.example` to an existing `.env` with random values, and never changes existing values.

### Exit check

`just access-check` (12 checks plus a storage check at the end of phase 3; 18 since phase 4 added the `superset` and `bi` checks; 21 since phase 5 added `ontop`), all passing:

- Trino: engineer reads bronze; analyst reads silver and gold; analyst is refused on bronze (by Polaris: `not authorized for op LOAD_TABLE_WITH_READ_DELEGATION`), cannot list bronze tables, cannot create tables, cannot use `lake_engineer` (Trino rule); a wrong password is refused.
- DuckDB, with no Trino involved: engineer reads bronze; analyst reads gold, is refused on bronze and cannot create a table.
- Storage: the credentials Polaris vends to the analyst for `gold.fct_orders` can list that table but cannot write inside it, write elsewhere or list the bucket.

A refusal only counts if the error says access was denied, so an unrelated failure cannot pass as a refusal.

### OpenMetadata

- `governance` profile: OpenMetadata server 2.1.2 (http://localhost:8585), its own Postgres database (user and password from `.env`), Elasticsearch, and a one-shot schema migration. No Airflow: the server runs with the pipeline client disabled, and ingestion runs on demand.
- `just catalog` runs `dbt docs generate`, then [scripts/openmetadata/catalog.py](../scripts/openmetadata/catalog.py) in the `om-ingest` container (the `metadata` CLI with the Trino and dbt connectors):
  1. replaces the default `admin` password with `OM_ADMIN_PASSWORD` on first run (login `admin@open-metadata.org`);
  2. ingests `bronze`, `silver`, `gold`, `semantic` and `metrics` (phase 4) from Trino's `lake_engineer` catalog as the `openmetadata` user;
  3. ingests dbt's manifest, catalog and run results: descriptions, tests and lineage bronze → silver → gold;
  4. registers each Olist CSV as a container (storage service `olist_raw_files`) and adds lineage CSV → bronze table through the pipeline `lakehouse_spark.load_bronze`;
  5. checks that `gold.fct_orders` traces back to the raw files.
- Result: 39 tables (10 bronze including `smoke`, 11 silver including seeds, 9 gold; since phase 4 also 2 semantic, 7 metrics) and lineage from every gold fact down to its CSV files. Safe to re-run.
- Memory with `core` + `governance`, measured after a full pipeline: about 7.5 GB (Trino 3.3 GB after dbt, Elasticsearch 1.7 GB, OpenMetadata 1.4 GB, Polaris 0.6 GB). A clean `just nuke`, `just up-gov`, `just pipeline`, `just access-check`, `just catalog` takes about 4 minutes.

### Findings

- Polaris grants take the form `{"grant": {...}}`. The Phase 1 setup sent the unwrapped form used in a Polaris guide; it returned 201, and root worked because `catalog_admin` already holds the privilege. Setup now uses the spec's form.
- Trino 484 starts with `launcher run`; `run-trino` no longer exists. `fs.native-s3.enabled` is now `fs.s3.enabled`.
- Trino reports a Polaris refusal as `ICEBERG_CATALOG_ERROR: Failed to load table`; the `ForbiddenException` is in the error's cause chain.
- OpenMetadata's own Postgres image creates its users with fixed passwords, so the lab uses its pinned Postgres image with an init script instead.
- OpenMetadata's lineage API returns at most 3 levels per call: exactly CSV → bronze → silver → gold.
- **Laptop sleep broke vended credentials** (found 2026-12-22). After the laptop slept about 19 hours with the stack running, every table load failed with S3 403 "The access key ID you provided does not exist", for every engine. Polaris caches vended credentials and times the cache with the Docker VM's clock, which stops while the host sleeps (the VM counted 0.4 h of the 19.2 h). It kept serving credentials that SeaweedFS, checking real time, had expired. Restarting Polaris fixed it; the lasting fix caps the cache at 60 s (`STORAGE_CREDENTIAL_CACHE_DURATION_SECONDS`), so after waking Polaris fetches fresh credentials within a minute. Access control was never affected: requests failed, nothing extra was allowed.

### Known lab shortcuts

- The Trino certificate is self-signed and its private key is readable by the lab's containers.
- OpenMetadata signs its tokens with the default key pair shipped in its image.
- Neither matters on a laptop; both would be replaced in any shared setup.

## Phase 4: metrics layer

Commands: `just semantic` (build, validate, metric tables, Ossie export), `just mf ...` (MetricFlow CLI), `just up-semantic` (core plus Superset, http://localhost:8088, login `admin` with `SUPERSET_ADMIN_PASSWORD`), `just superset` (connection, datasets, charts, dashboard), `just metrics-check`, `just trino superset`.

### MetricFlow

- dbt-metricflow 0.16.0 (metricflow 0.214.0) with the `dbt-trino` extra, in the tools image. `mf` queries Trino as the engineer, through dbt's profile.
- [dbt/models/semantic/](../dbt/models/semantic/):
  - `metricflow_time_spine`: one row per day, 2016 to 2019.
  - `customer_delivered_orders`: one row per person with a sale and their number of sales. It supports the repeat-customer definition and lives in the `semantic` namespace, not in gold.
  - [semantic_models.yml](../dbt/models/semantic/semantic_models.yml): `orders`, `order_items`, `payments`, `reviews` over the gold facts; `customers`, `products`, `sellers` over the dimensions; `customer_sales` over the helper model.
    - Entities are `order_id`, `order_item`, `payment`, `review`, `customer`, `product` and `seller`. `customer` is `customer_unique_id`, a person.
    - Every delivered-only rule is written out as a measure expression, so the definition can be read in the manifest and the Ossie file.
  - [metrics.yml](../dbt/models/semantic/metrics.yml): 16 metrics.
    - Revenue: `gmv` (revenue), `gmv_plus_freight`, `payments_delivered`.
    - Volume: `orders_placed`, `delivered_orders` (sales), `items_sold`, `average_order_value`.
    - Delivery: `late_deliveries`, `late_delivery_rate`.
    - Customers: `customers`, `customers_with_sale`, `repeat_customers`, `repeat_customer_rate`.
    - Reviews: `reviews`, `review_score_sum`, `average_review_score`.
  - Only simple and ratio metrics are used.
- Dimensions reach across entities. For example, GMV can be split by `customer__region_name`, `product__category_name_en`, `seller__region_name` or `metric_time__month`. Payments reach customers only through orders (two hops), so `payments_delivered` is not split by customer.
- Repeat customers are dated by the person's first sale (`customer_sales.first_sale_date`).

### Metric tables and Superset

- [scripts/semantic/metric_tables.py](../scripts/semantic/metric_tables.py) writes 7 tables in `lake_engineer.metrics`: `sales_monthly`, `sales_by_customer_state`, `sales_by_category`, `sales_by_seller_state`, `payments_by_type`, `customers_by_first_sale_month`, `customers_by_region`.
  - Each table is one MetricFlow query, run as `CREATE OR REPLACE TABLE`. No business logic is written by hand. Since phase 7 the SQL comes from MetricFlow as a library ([scripts/semantic/mf_sql.py](../scripts/semantic/mf_sql.py)), the same SQL `mf query --explain` prints.
  - Each ratio is stored next to its numerator and denominator.
- Superset 6.1.0 (`semantic` profile) is built with the Trino driver and keeps its metadata in SQLite on a volume.
  - [scripts/bi/superset_setup.py](../scripts/bi/superset_setup.py) uses the REST API and is safe to re-run.
  - It connects to Trino over HTTPS as `superset` (catalog `lake_bi`) and creates one dataset per metric table.
  - It saves Superset metrics named, labelled and described as in MetricFlow. Ratios are `SUM(numerator) / SUM(denominator)`, so they stay correct at any grouping.
  - It also creates 8 charts and the dashboard "Olist sales (metrics layer)".

### Ossie export

`just semantic` converts `target/semantic_manifest.json` with the Apache Ossie dbt converter (`ossie-dbt msi-to-ossie`) into [semantic/olist.ossie.yaml](../semantic/olist.ossie.yaml).
- What the export contains:
  - The 7 datasets, with their relationships, all 16 metrics with labels and descriptions, and the time spine as a dbt extension.
  - Nothing is dropped, and the converter printed no warnings.
- Neither package is on PyPI. `apache-ossie` (core types, `python/` in apache/ossie) and `apache-ossie-dbt` (`dbt/` in apache/ossie-converters) are installed from pinned commits.
- The converter marks any SQL using `CAST` as non-portable and keeps it under `nonportable_dialects: ANSI_SQL`. This applies to `delivery_date`, `is_late`, `late_deliveries` and `late_delivery_rate`. The definition is still there; the converter only declines to promise that every warehouse reads it the same way.

### Exit check

A clean `just nuke`, `up-gov`, `up-semantic`, `smoke`, `pipeline`, `semantic`, `superset`, `access-check`, `metrics-check`, `catalog` passes end to end in about 5.5 minutes.

`just metrics-check`: 38 checks, all passing. Each compares a value with the reference values in [Business definitions](#business-definitions):
- MetricFlow directly: 8 metrics.
- The sum of each metric over every metric table that carries it, read by Trino as `superset`: 18 checks.
- The same, read by DuckDB as `bi`, plus the late-delivery rate re-aggregated from its parts: 8 checks.
- Superset's chart data API on the four headline charts: 4 checks. These are skipped if Superset is not running.

`just access-check` adds these:
- `superset` and `bi` read `metrics`.
- Polaris refuses both on gold.
- Trino's rule refuses `superset` on `lake_analyst`.

### Findings

- `order` is a reserved word in Trino, and MetricFlow uses entity names as unquoted SQL aliases. That is why the order entity is called `order_id`.
- A semantic model with dimensions needs a primary entity. `customer_sales` declares `primary_entity: customer_sale` and joins to customers through its `customer` key (type `unique`).
- **Readers need `VIEW_LIST` as well as table grants.** Trino's Iceberg REST connector lists views along with tables (`information_schema.tables`, which Superset uses to find tables), and the listing fails if the principal may not list views. Read grants now include `VIEW_LIST` and `VIEW_READ_PROPERTIES`.
- Trino reads its catalog files at start. A new file in `compose/trino/catalog` needs a Trino restart, and `docker compose up` does not restart a container whose service definition is unchanged.
- The Superset 6.1.0 image runs Python 3.10, and the Trino client 0.341.0 needs 3.11. Superset gets 0.340.0 (`SUPERSET_TRINO_PY_VERSION`).
- Superset's dataset update requires every metric it already has, including its default `COUNT(*)`, to be sent back with its expression.

## Phase 5: ontology

Commands:
- `just up-ontology`: core plus Ontop. SPARQL is at http://localhost:8081/sparql, with Ontop's query page at http://localhost:8081.
- `just ontology`: writes the generated files and restarts Ontop.
- `just ontology-check`, `just shapes-test`, `just hooks`, `just trino ontop`.

### Files ([ontology/](../ontology/))

| File | What it is | Written by |
| --- | --- | --- |
| [olist.ttl](../ontology/olist.ttl) | OWL 2 QL, as described below | hand |
| [vocab/categories.ttl](../ontology/vocab/categories.ttl) | SKOS scheme of 73 product categories, with English and Portuguese labels and the source name as `skos:notation` | `just ontology`, from `silver.product_categories` |
| [vocab/geography.ttl](../ontology/vocab/geography.ttl) | SKOS scheme of 5 regions with the 27 states as narrower concepts | `just ontology`, from `gold.dim_geography` |
| [metrics.ttl](../ontology/metrics.ttl) | One `:Metric` for each of the 16 metrics: label, definition, SQL expression and `:measures` (e.g. GMV measures `:Sale`) | `just ontology`, from the Ossie file |
| [mappings/olist.obda](../ontology/mappings/olist.obda) | Ontop mapping onto gold and `semantic` | hand |
| [mappings/lenses.json](../ontology/mappings/lenses.json) | Primary and foreign keys of the tables, which Trino does not report | hand |
| [mappings/olist.r2rml.ttl](../ontology/mappings/olist.r2rml.ttl) | W3C R2RML form of the mapping, with lens names replaced by the real tables | `just ontology` |
| [shapes/olist-shapes.ttl](../ontology/shapes/olist-shapes.ttl) | 9 SHACL shapes, with test graphs in `shapes/tests/` | hand |
| [queries/](../ontology/queries/) | The trap questions in SPARQL, each with its expected value | hand |
| [summary.md](../ontology/summary.md) | The ontology as text for the AI model (condition C, phase 6) | `just ontology` |

What `olist.ttl` contains:
- **11 classes:**
  - `:Customer` (a person) and its subclass `:RepeatCustomer`.
  - `:Order`, its subclass `:Sale`, and `:LateDelivery`, a subclass of `:Sale`.
  - `:OrderItem`, `:Product`, `:Seller`, `:Payment`, `:Review` and `:Metric`.
- **Properties:** 10 relationships and 16 attributes.
- **Alignment with schema.org:** `:Order` and `:Product` are equivalent to schema.org's classes. `:Customer`, `:Seller` and `:Review` are subclasses of `schema:Person`, `schema:Organization` and `schema:Review`.
- **Business definitions:** each one is in an `rdfs:comment` written for a reader, AI or human.

The fixed facts (the SKOS files and `metrics.ttl`) are merged into `build/facts.ttl`, which is not in Git, and Ontop loads them. A query can therefore join live data to the vocabularies. For example, "repeat customers in the South" combines the customer mapping with `skos:broader` from the geography file.

### How the definitions are applied

- `:Customer` IRIs are built from `customer_unique_id`. `customer_id` is not mapped at all.
- Membership of three classes is decided by the mapping's SQL, because OWL 2 QL cannot express it:
  - `:Sale`: `order_status = 'delivered'`.
  - `:LateDelivery`: delivered, and `date(delivered) > date(estimated)`.
  - `:RepeatCustomer`: more than one delivered order, read from `semantic.customer_delivered_orders`, the table MetricFlow uses.
- The definitions also exist as plain data (`:deliveryDate`, `:estimatedDeliveryDate`, `:deliveredOrderCount`). One query works out late deliveries from the dates alone and must give the same count.

### Exit check

`just ontology-check`: 3 shape tests plus 9 checks, all passing.

**Shape tests** (no stack needed):
- Every Turtle file parses.
- `shapes/tests/valid.ttl` conforms.
- `shapes/tests/invalid.ttl` has one fault per shape, and all 9 must be reported.

**SPARQL on Ontop:** 7 queries, each answered in under a second.

| Query | Value |
| --- | --- |
| GMV | 13,221,498.11 |
| Sales | 96,478 |
| Late deliveries, by the class | 6,534 |
| Late deliveries, from the dates | 6,534 |
| Customers | 96,096 |
| Repeat customers | 2,801 |
| Repeat customers in the South (PLAN.md's example) | 391 |

**SHACL** on November 2017, the busiest month:
- The sample is the month's orders and everything they reach, about 258,000 triples. Fetching takes about 16 seconds and validating 5.
- No violations.
- One warning: the month's single sale without a delivery date. The expected count comes from a SPARQL count over the same month.
- Another month can be checked with `--month YYYY-MM`.

`just access-check` adds these checks for `ontop`:
- It reads gold and `semantic`.
- Polaris refuses it on bronze.
- Trino's rule refuses it on `lake_engineer`.

### Findings

- **SHACL found a mapping bug on its first run.** Ontop drops `CAST(x AS DATE)` from a mapping's select list when it builds values. It kept the cast in filters, so every count was right. The result was dates such as `2017-12-02 00:22:41.000000` typed as `xsd:date`, which is invalid RDF; SHACL reported 7,289 of them in one month. The mapping now uses Trino's `date(x)`, and `invalid.ttl` keeps a case of this fault.
- Ontop needs a default schema in the JDBC URL (`/lake_analyst/gold`), even when every table is named through a lens.
- The `.obda` mapping format does not accept `#` comments.
- Docker's `ADD` created the driver folder in the Ontop image with mode 700 for root, while the image runs as the user `ontop`. The Dockerfile now sets the mode.
- The Trino JDBC driver 484 is compiled for Java 11 (class version 55), so it runs on the Ontop image's JDK 11.
- `ontop materialize` writes the full graph (3.2 million triples, 568 MB) in 72 seconds. That size is why SHACL runs on one month.
- Trino reads `rules.json` only at start, so a new Trino user needs a Trino restart. A fresh `just up` handles this.
- `ontop mapping to-r2rml` names the triples maps of a split mapping (`payments` has two subjects) `payments-<random UUID>`, and writes statements in a different order each run. [r2rml.py](../scripts/ontology/r2rml.py) renames these maps `payments-1` and `payments-2`, numbered by content, and writes the graph in canonical form. Re-running `just ontology` now leaves the file unchanged. Found and fixed in phase 6.

## Phase 6: AI experiment

Does a model answer business questions better with a metrics layer or an ontology than with tables alone? Each question is asked in three conditions:

| Condition | The model is told | Tools |
| --- | --- | --- |
| A, raw | The task, and gold's table and column names and types (no descriptions) | `run_sql` |
| B, metrics | A, plus every metric and dimension of the metrics layer with its description | `run_sql`, `query_metric` |
| C, ontology | A, plus the ontology summary: classes, relationships, attributes, vocabularies, metrics | `run_sql`, `run_sparql` |

The contexts are generated (`just experiment-context`) into [experiment/contexts/](../experiment/contexts/), so the exact text each model saw is in Git. C leaves out the summary's example queries, because those are the phase 5 check queries and sit close to the trap answers. A neutral example (orders by status) replaces them.

### Files

- [experiment/models.yaml](../experiment/models.yaml): the models, with provider, temperature, token limit and the tool-call limit (15).
- [experiment/questions.yaml](../experiment/questions.yaml): the 10 questions, with gold SQL. Written by the project owner; `just experiment-gold` prints every gold answer for review.
- [experiment/questions-dryrun.yaml](../experiment/questions-dryrun.yaml): two placeholder questions to test the harness and a model's tool calling.
- [scripts/experiment/](../scripts/experiment/):
  - `harness.py` runs the conversations.
  - `tools.py` holds the tools.
  - `score.py` handles scoring.
  - `results.py` writes the results table.
  - `report.py` writes [experiment/report.md](../experiment/report.md).
  - `context.py` builds the contexts.
  - `gold.py` prints the gold answers.
  - `tools_smoke.py` checks the tools with no model involved.

### How a run works

1. **Conversation.** Each question, condition and repeat is one conversation. The system message is the context and the user message is the question. The model calls tools until it calls `submit_answer`, which takes `{value, rows[{label, value}], explanation}`.
   - At 15 tool calls the model is told to submit, and `submit_answer` is forced.
   - A model that replies with text instead of a tool call is reminded once.
   - Tool errors go back to the model as text, so it can correct itself.
2. **Tools.**
   - `run_sql`: Trino as `ai`, read-only, gold only, at most 50 rows shown.
   - `query_metric`: takes metric and dimension names and is checked against the manifest. MetricFlow compiles the SQL (`mf query --explain`), which runs on `lake_analyst` as the read-only `analyst`.
   - `run_sparql`: the Ontop endpoint.
3. **Scoring** ([score.py](../scripts/experiment/score.py)).
   - Each question's gold SQL runs as the engineer.
   - Counts must match exactly. Amounts must be within 0.5%.
   - A list must have the same labels and every value right. Labels are compared ignoring case, accents and punctuation, and through the SKOS vocabularies, so "South", "Sul" and "sul" are the same region and "São Paulo" matches "SP". Without that, condition C, which sees the English labels, would be marked wrong for naming a region in English.
4. **Records.**
   - One row per conversation in the Iceberg table `lake_engineer.experiment.runs`. Each row holds:
     - the answer, the gold answer, and whether it was correct;
     - tool call counts and errors;
     - tokens, cost (from OpenRouter's usage) and time;
     - the provider requested (`provider`) and the one OpenRouter actually routed to (`served_by`);
     - the layers version (`git describe`) and the question file's hash.
   - The full transcript goes to `experiment/runs/<batch>/` (git-ignored).
5. **Report** (`just experiment-report`). For each model and condition:
   - accuracy over all runs;
   - questions answered correctly by the majority of repeats;
   - consistency: the share of questions whose repeats all gave the same answer;
   - median tool calls, cost and median time.

   A table per question follows. By default the report uses each model's latest batch that is not a dry run.

### Recipes

| Recipe | Does |
| --- | --- |
| `just experiment-context` | Writes the three contexts |
| `just experiment-smoke` | Calls each tool directly: 11 checks, no model |
| `just experiment-gold [questions=…]` | Prints every gold answer |
| `just experiment-dryrun [model]` | Two placeholder questions, 1 repeat, all conditions |
| `just experiment [model] [--only q01] [--repeats N] [--conditions A,B]` | The experiment for one model |
| `just experiment-report` | Writes experiment/report.md |

The experiment needs `just up-ontology` (Ontop) and `OPENROUTER_API_KEY` in `.env`. Set a credit limit on the key in OpenRouter.

**Local model** (`--model local`): gpt-oss 20B in Ollama on the host, which the tools container reaches at `host.docker.internal:11434`.
- `just experiment-ollama` creates `gpt-oss-lab` from [experiment/ollama/gpt-oss-lab.Modelfile](../experiment/ollama/gpt-oss-lab.Modelfile): gpt-oss with a 32k context. Ollama's OpenAI-compatible API cannot set the context per request, and its default is too short.
- In [models.yaml](../experiment/models.yaml), the model entry has:
  - `api_key_env: null`, as Ollama needs no key;
  - a 900-second timeout;
  - `workers: 1`, as Ollama serves one request at a time.
- `--workers` now defaults to the model's own setting.
- **Answer schema check:** the harness checks each `submit_answer` against its schema. Each row must be exactly `{label, value}`, and values must be numbers. A breaking answer goes back to the model as an error, at most twice; after that, the last one is recorded as it is.
  - Ollama does not enforce tool schemas, and gpt-oss named the row keys itself in 56 of 90 conversations. All of them were fixed on resubmission.
  - All 103 answers of the earlier OpenRouter runs pass the check.

### Checks so far

- **`just access-check`** (26/26) adds these checks for `ai`:
  - It reads gold.
  - Polaris refuses it on `semantic`, `metrics` and silver.
  - Trino's rule refuses it on `lake_analyst`.
- **`just experiment-smoke`** (11/11):
  - `run_sql` reads gold, and is refused on `semantic`, on another catalog and on a write.
  - `query_metric` gives GMV 13,221,498.11 and late deliveries by region, and rejects an invalid metric name.
  - `run_sparql` counts 96,478 sales and lists the regions' labels.
  - Each tool is refused in a condition that does not offer it.
- **Scorer:** label synonyms, the 0.5% tolerance and exact counts were checked by hand.
  - GMV plus freight is not accepted as GMV.
- **`just experiment-gold experiment/questions-dryrun.yaml`:** runs.
- **Rescoring** (`just experiment-rescore <batch> [--dry-run]`): scores stored answers again with the current scorer and question settings, with no model calls. The first verdict is kept in `correct_initial`, and the report shows both. Used once, after the first small-model run: identifier labels with extra text now match, and q02's tolerance went from 1% to 5% (reasons in REPORT.md section 15).
- **Dry run** (`just experiment-dryrun`, 2 placeholder questions × 3 conditions, 1 repeat):

  | Model | Correct | Tool errors | Cost | Time per conversation |
  | --- | --- | --- | --- | --- |
  | strong (Claude Sonnet 5.6, Anthropic) | 6/6 | 0 | $0.104 | 4–7 s |
  | small (Qwen3.6 27B, DeepInfra fp8) | 6/6 | 0 | $0.023 | 9–12 s |
  | local (gpt-oss 20B, Ollama) | 6/6 (3/6 before the answer schema check) | 9 | none | 10–28 s |

  - Both models called tools and `submit_answer` correctly.
  - In B, both used `query_metric` for the total orders.
  - Neither used SPARQL in C, which is expected for questions this simple.
  - C's longer context makes it the most expensive condition: about 2.5 times A's prompt tokens for the strong model.

### Findings

- Gold stores region names in Portuguese (`Sul`), while the ontology's SKOS labels are English and Portuguese. That is why labels are matched through the vocabularies.
- The ontology summary called the geography prefix `geo1:` (rdflib's name for it) and never declared `cat:` or `geo:`. The C context now declares both, as `geo:`.
- Only 38% of gpt-oss (14 GB with its context) fits on the laptop's 8 GB GPU, where Ollama sees 6.5 GiB free. It writes 22 tokens per second, against 67 for the small model on OpenRouter.
- A smaller model was tried and stopped after 14 conversations, and its rows were deleted. It was Qwen3.5 9B, with 83% of it on the GPU. It wrote 29 tokens per second but reasoned more, so it was no faster per conversation.

## Phase 7: Databricks Free Edition

The local lab stays as it is. Databricks is a second target, driven by `just databricks-…` recipes from the tools container with `DATABRICKS_HOST` and `DATABRICKS_TOKEN` from `.env`. Shared code takes its location as parameters, and the local values are the defaults.

### Day-one check

`just databricks-day-one` ([scripts/databricks/day_one.py](../scripts/databricks/day_one.py)) tests what Free Edition allows before the port relies on it. All 8 checks pass, so every step can take its preferred path:

| Check | Result | Path |
| --- | --- | --- |
| Token login | ok | dbt and the scripts run from the laptop with a personal access token |
| SQL warehouse | Serverless Starter Warehouse, 2X-Small, DBSQL 2026.49 | All SQL runs on this one warehouse |
| Create a catalog | ok | Own `lakehouse` catalog, not the default `workspace` |
| Managed Iceberg | ok (Delta also works) | Managed Iceberg, the same table format as the local lake |
| Metric view | YAML version 1.1, queried with `measure()` | Metric views generated from the MetricFlow metrics |
| Volume upload, `read_files` | ok | The CSVs are uploaded to a volume |
| Git folder | cloned the public repo | Kept at `/Workspace/Users/<user>/lakehouse` |

### Bronze

- `just databricks-upload` ([scripts/databricks/upload.py](../scripts/databricks/upload.py)) creates the `lakehouse` catalog with schemas raw, bronze, silver, gold, semantic and metrics. It uploads the nine CSVs to the volume `lakehouse.raw.olist` and checks each size against the checksum manifest. A file already there at the right size is skipped.
- [databricks/databricks.yml](../databricks/databricks.yml) is a Databricks Asset Bundle with one job, `lakehouse`, deployed in development mode. Its `bronze` task runs [ingest/load_bronze.py](../ingest/load_bronze.py) on serverless compute with `--raw /Volumes/lakehouse/raw/olist --namespace lakehouse.bronze`. The script and its row-count check are the same ones used locally.
- `just databricks-bronze` deploys and runs that task. It loads all nine tables, and every row count matches the csv-module count and the local bronze.

### dbt

One dbt project builds both platforms. The `databricks` target in [dbt/profiles.yml](../dbt/profiles.yml) uses the token, and the recipe looks up the warehouse's HTTP path. Databricks runs write to `dbt/target-databricks/`, so the local manifest that MetricFlow and the experiment read stays untouched.

| Difference | Trino (local) | Databricks | Where |
| --- | --- | --- | --- |
| Timestamp without time zone | `timestamp(6)` | `timestamp_ntz` (Databricks' plain `timestamp` has a zone) | `timestamp_type()` in [macros/portability.sql](../dbt/macros/portability.sql) |
| Calendar for the time spine | `unnest(sequence(...)) as t(d)` | `explode(sequence(...))` | `days_between()` in the same file |
| String type in seeds | `varchar` | `string` | `target.type` switch in [seeds.yml](../dbt/seeds/seeds.yml) |
| Composite-key tests | `cast(... as varchar)` | no length-free `varchar` | generic test `unique_combination` in [macros/tests.sql](../dbt/macros/tests.sql), the same on both |
| Source catalog | `lake_engineer` | `lakehouse` | `{{ target.database }}` in [sources.yml](../dbt/models/sources.yml) |
| Iceberg tables | the catalog is Iceberg | `table_format: iceberg` plus the `use_managed_iceberg` flag | [dbt_project.yml](../dbt/dbt_project.yml) |

The rest of the SQL (`count_if`, `nullif`, window functions, `decimal`, `double`) runs unchanged on both. `just dbt-databricks build` gives the same result as the local build: 99 pass plus the known warning (8 delivered orders without a delivery date).

The bundle's `dbt` task runs `dbt build` in the workspace after `bronze`, on the SQL warehouse, with a profile the job generates. `just databricks-run` runs both tasks; the whole job takes about 3.5 minutes.

### Metrics

The business definitions stay in [dbt/models/semantic](../dbt/models/semantic). Databricks gets them in two forms, both generated:

- **MetricFlow SQL.** [scripts/semantic/mf_sql.py](../scripts/semantic/mf_sql.py) uses MetricFlow as a library. It loads a semantic manifest (`dbt/target` locally, `dbt/target-databricks` for Databricks) and renders a query with that engine's SQL renderer, without a connection. The `mf` CLI can't do this, because it always reads `dbt/target` and the default profile. `metric_tables.py --platform databricks` (`just databricks-metrics`) uses it to write the same seven metric tables in `lakehouse.metrics`. The local tables use the same code path, and `just metrics-check` still passes 38/38.
- **Unity Catalog metric views.** [scripts/semantic/metric_views.py](../scripts/semantic/metric_views.py) (`just databricks-metric-views`) writes one dbt model per semantic model into [dbt/models/metric_views](../dbt/models/metric_views). Each is materialized as a metric view (dbt-databricks' `metric_view`), and is enabled on the databricks target only.
  - The source is the semantic model's gold table.
  - Each foreign or unique entity becomes a join to the model where it is the primary key, named after that model.
  - Dimensions keep MetricFlow's names, such as `customer__region_name`.
  - Simple metrics become measures (aggregate plus expression), and ratio metrics whose parts share a view become `SUM(a) / SUM(b)`.
  - The generated files are committed. The bundle job's `dbt build` creates the views.

| View | Source | Joins | Measures |
| --- | --- | --- | --- |
| `mv_orders` | fct_orders | customers | orders_placed, delivered_orders, late_deliveries, late_delivery_rate, customers |
| `mv_order_items` | fct_order_items | orders, products, sellers, customers | gmv, gmv_plus_freight, items_sold |
| `mv_payments` | fct_payments | orders | payments_delivered |
| `mv_reviews` | fct_order_reviews | orders | reviews, review_score_sum, average_review_score |
| `mv_customer_sales` | customer_delivered_orders | customers | customers_with_sale, repeat_customers, repeat_customer_rate |

`average_order_value` (GMV divided by delivered orders) is the one metric no view can hold. A metric view has one source, and the two parts come from two semantic models. The generator lists it rather than define it a second way. It is still in MetricFlow and in `metrics.sales_*`.

Rerun `just databricks-metric-views` whenever the semantic models change.

### Ontology

Ontop 5.5 supports Databricks. It maps the driver class `com.databricks.client.jdbc.Driver` to its Spark SQL dialect (metadata provider, serialiser, functions, types). The Ontop image now carries Databricks' open-source JDBC driver (3.5.0, one jar) next to Trino's.

- The new service `ontop-databricks` (profile `databricks`, http://localhost:8082/sparql) runs the same ontology, mapping, lenses and facts as `ontop`. Nothing in [ontology/](../ontology/) changed: the mapping SQL (`date()`, `WHERE`, plain columns) and the two-part lens names (`gold.fct_orders`) work as they are.
- [compose/ontop/entrypoint.sh](../compose/ontop/entrypoint.sh) chooses the connection with `ONTOP_DB`. With `databricks`, it builds the JDBC URL from `DATABRICKS_HOST`, the warehouse HTTP path and catalog `lakehouse` (schema `gold`). Connection settings are in [ontology/ontop/databricks.properties](../ontology/ontop/databricks.properties).
- Ontop logs in as the read-only service principal `lakehouse-analyst` (OAuth machine to machine, `AuthMech=11`), like the local `ontop` user on the analyst catalog. The personal token never reaches the container, and the query history shows Ontop's SQL running as `lakehouse-analyst`.
- `just databricks-ontop` looks up the warehouse's HTTP path, creates a 7-day secret for the analyst and starts the service. Rerun it to renew the secret. `just databricks-ontology-check` runs [scripts/ontology/check.py](../scripts/ontology/check.py) against it with `--endpoint`.
- The result is 9/9, the same as locally: the 7 SPARQL reference values, no SHACL violations, and only the known warning. The one-month SHACL sample has 258,189 triples on both platforms.

### Access

The local roles become one service principal each, with Unity Catalog grants ([scripts/databricks/roles.py](../scripts/databricks/roles.py)):

| Role | Local (Polaris catalog, Trino user) | Databricks | Schemas it reads |
| --- | --- | --- | --- |
| engineer | `lake_engineer`, engineer | the workspace user, owner of the `lakehouse` catalog | all, and writes |
| analyst | `lake_analyst`, analyst and ontop | service principal `lakehouse-analyst` (also Ontop's login) | silver, gold, semantic, metrics |
| bi | `lake_bi`, superset | service principal `lakehouse-bi` | metrics |
| ai | `lake_ai`, ai | service principal `lakehouse-ai` | gold |

- `just databricks-grants` ([grants.py](../scripts/databricks/grants.py)) creates the service principals (with Databricks SQL access) and grants CAN_USE on the warehouse, USE CATALOG, and USE SCHEMA plus SELECT on each role's schemas. It revokes everything on the other schemas, and is safe to re-run.
- Service principals log in with OAuth secrets that are created when needed, with a lifetime: an hour for the checks, 7 days for Ontop. Expired and surplus secrets are deleted, so no role secret is kept in `.env`.
- `just databricks-access-check` ([access_check.py](../scripts/databricks/access_check.py)) has each role read one table of every schema, including the volume in `raw`, and try to write. The result is 22/22: each role reads its own schemas, is refused everywhere else and cannot write. bi reads GMV through `mv_order_items` without access to gold, because a metric view runs with its owner's rights. That matches the local `lake_bi`, which reads only the metric tables.

### Genie (optional)

[scripts/databricks/genie.py](../scripts/databricks/genie.py) (`just databricks-genie`) creates or updates the Genie space "Olist lakehouse (metric views)" through the Genie API. The space is defined in code, like everything else.
- The data is the five metric views and nothing else, the counterpart of the experiment's condition B.
- Its single text instruction is generated, in three parts:
  - from the semantic manifest: answer with the measures, which carry the definitions;
  - also from the manifest: `average_order_value` spelled out as MetricFlow defines it, since no metric view can hold it;
  - from the ontology's SKOS vocabulary: the data's Portuguese region names with their English labels.
- `just databricks-genie-check [--repeats N]` asks six reference questions through the conversation API and compares the first value of each answer with the reference value.

| Space | Total revenue, sales, late deliveries, repeat customers, average order value | Repeat customers in the South | Total |
| --- | --- | --- | --- |
| metric views only (`--no-vocab`) | 15/15 | 1/3: filtered `LIKE 'South%'` or `'%south%'`, found nothing | 16/18 |
| metric views plus the region vocabulary | 15/15 | 3/3 | 18/18 |

That is the experiment's pattern again, with a different model. The metrics layer settles the definitions: revenue, sales and lateness came out right every time, and so did average order value, computed across two views as the instruction says. A business word that differs from the stored value needs the ontology's vocabulary.

A second space, "Olist lakehouse (metric views and gold)" (`just databricks-genie --space gold`), adds the nine gold tables and leaves out the region vocabulary.
- [scripts/databricks/genie_experiment.py](../scripts/databricks/genie_experiment.py) (`just databricks-genie-experiment [--repeats N] [--only q01,...]`) asks it the experiment's ten questions and scores each answer against the reference SQL on the local Trino.
- An answer counts as right if any pairing of a label column and a value column matches.
- Transcripts go to `experiment/runs/genie-*.jsonl`, which git ignores.
- For the gold descriptions to reach Genie, gold sets `persist_docs` (table comments) and the post-hook `column_comments()` ([portability.sql](../dbt/macros/portability.sql)) on Databricks only. dbt-databricks 1.13.2 skips column comments on managed Iceberg, but Unity Catalog accepts `COMMENT ON COLUMN`. All 86 gold columns carry their description.

| Gold space | Total |
| --- | --- |
| with "use gold only where the metric views cannot answer" | 17/30 |
| that sentence removed | 15/30 |
| gold column descriptions added | 17/30 |

- The five metric-view questions were right every time.
- The questions that need single customers, products or orders were mostly wrong. Genie answered them by city or category from the metric views.
- REPORT.md section 16 has the per-question table.

Findings:
- The Genie API takes the space as a serialised definition (format version 2), with at most one text instruction. Its `content` is a list of paragraphs.
- A new space appears in `list_spaces` only after a short delay.
- dbt-databricks' `persist_docs` logs "requested to update column comments, but file format parquet does not support that" for managed Iceberg tables and writes only the table comment.

### External write (tried, removed)

A test had the lab's Spark write into Unity Catalog through its Iceberg REST endpoint: one month of local gold orders, then a second month appended.
- The writer was a service principal `lakehouse-writer`, allowed to write to one schema, `landing`.
- It logged in with OAuth M2M, and asked for vended credentials.

On Free Edition it cannot work:
- The endpoint lists tables and serves metadata, but returns no storage credentials, even to the owner.
- It refuses to create tables, for the writer and the owner alike.
- The temporary table credentials API asks for `EXTERNAL USE SCHEMA`, and granting that fails with "not applicable… privilege version of the metastore 1.0".
- Turning on the metastore's external data access setting (`external_access_enabled`) changed nothing.

The test was removed: its code, the `landing` schema and the service principal. The setting is off again. Details are in REPORT.md section 16, and the architecture questions behind the test are in [DATABRICKS-NOTES.md](DATABRICKS-NOTES.md).

### Check

`just databricks-check` ([scripts/databricks/check.py](../scripts/databricks/check.py)) compares Databricks with the local lakehouse:
- row counts of all 20 tables dbt builds;
- in gold, the sum of every numeric column and the earliest and latest value of every timestamp (58 aggregates);
- the 8 reference values;
- the format of every model on Databricks, which must be managed Iceberg;
- the 7 metric tables: row counts and the sum of every numeric column, against the local ones;
- the metric views: the 8 reference values through `measure()`, and GMV, sales, late delivery rate and repeat customers by the customer's region, against MetricFlow on the local lab (this tests the views' joins).

All pass.

### Findings

- The Unity Catalog tables API reports `data_source_format: DELTA` for managed Iceberg tables, including ones created with SQL `USING ICEBERG`. `DESCRIBE EXTENDED` gives the provider as `iceberg`, and Unity Catalog's Iceberg REST catalog (`/api/2.1/unity-catalog/iceberg-rest`) serves the tables as Iceberg format version 2. Check the provider, not the API field.
- dbt-databricks 1.13 caps its Databricks libraries: databricks-sdk below 0.158 and databricks-sql-connector below 4.9.1. [compose/versions.env](../compose/versions.env) pins the newest releases inside those caps.
- A metric view's `source:` must be quoted in the YAML when it contains backticks.
- dbt-trino does not ignore `table_format`: it turns it into a `type` table property, and the Iceberg catalog rejects that. The setting is therefore `iceberg` on Databricks and empty on Trino.
- dbt-databricks allows Iceberg only for tables, incrementals and snapshots, so the two seeds are Delta on Databricks.
- Jinja inside a generic test's `column_name` argument is not rendered, which is why the composite-key tests became `unique_combination`.
- Databricks rejects `cast(x as varchar)` without a length. Jinja is rendered in semantic model expressions, so the two composite entity keys use a `target.type` switch (`varchar` or `string`).
- In a metric view, a join named like a source column (`order_id`) makes references to that column ambiguous. Joins are named after the semantic model instead.
- The metric tables stay a laptop step (`just databricks-metrics`), because they need MetricFlow, which the job environment doesn't install. The metric views are the Databricks-native form of the same definitions, and the job builds them.
- Groups created through the workspace API are workspace-local, and Unity Catalog grants refuse them ("Could not find principal"), because it accepts only account groups. Grants therefore go to the service principals.
- Free Edition refuses on-behalf-of tokens for service principals ("does not have permission to use tokens"), but OAuth secrets work.
- The Databricks SDK refuses a configuration that has both a token (from the environment) and an OAuth secret. Logins as a service principal therefore set `auth_type="oauth-m2m"`.
- Bundle sync does not apply `.gitignore` to paths outside the bundle folder; [databricks.yml](../databricks/databricks.yml) excludes dbt's `target/`, `target-databricks/` and `logs/` explicitly.

## Open items for later phases

- Phase 6:
  - Done: 10 questions with gold SQL ([experiment/questions.yaml](../experiment/questions.yaml)), layers tagged `layers-v1`, small model run (43% / 93% / 100% for A / B / C), local model run (gpt-oss 20B in Ollama: 33% / 87% / 90%); [REPORT.md](REPORT.md) section 15.
  - The strong model is not run, to save cost. Cheaper options if wanted: a partial run (trap questions or 1 repeat), or prompt caching.
  - Candidate fix for `layers-v2`: the metrics layer's `order_id__is_late = false` covers undelivered orders too, which cost condition B two runs of q10. A delivery-status dimension (late, on time, not delivered) would separate them.
