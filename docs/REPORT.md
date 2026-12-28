# Local lakehouse lab: project report

**Status:** phases 1 to 7 built and checked: the AI experiment ran for a small hosted model and a local model (section 15), and the lakehouse is ported to Databricks Free Edition (section 16). Phase 8 (Kubernetes) is deferred.
**Last updated:** 2026-12-28 · Domenico Del Vecchio

This report is meant to be read on its own: it explains what the lab is for, how it is built, what data it holds and how it is checked, without needing the plan ([PLAN.md](PLAN.md)) or the build log ([IMPLEMENTATION.md](IMPLEMENTATION.md)). Diagrams are written in Mermaid; they render on GitHub and GitLab, and in VS Code with a Mermaid preview extension. Screenshots are taken from the running lab by `just report-screenshots`.

## Contents

1. [Summary](#1-summary)
2. [Why this lab exists](#2-why-this-lab-exists)
3. [Concepts in two minutes](#3-concepts-in-two-minutes)
4. [Architecture](#4-architecture)
5. [The dataset](#5-the-dataset)
6. [Ingestion and the bronze layer](#6-ingestion-and-the-bronze-layer)
7. [The silver layer](#7-the-silver-layer)
8. [The gold layer](#8-the-gold-layer)
9. [Business definitions](#9-business-definitions)
10. [Access control](#10-access-control)
11. [Metadata, discovery and lineage](#11-metadata-discovery-and-lineage)
12. [The metrics layer](#12-the-metrics-layer)
13. [The ontology](#13-the-ontology)
14. [How the lab checks itself](#14-how-the-lab-checks-itself)
15. [The AI experiment](#15-the-ai-experiment)
16. [The Databricks bridge](#16-the-databricks-bridge)
17. [Findings worth knowing](#17-findings-worth-knowing)
18. [Running the lab](#18-running-the-lab)
19. [What comes next](#19-what-comes-next)
20. [Appendix: versions and repository layout](#20-appendix-versions-and-repository-layout)

---

## 1. Summary

The lab is a small but complete data lakehouse that runs on one laptop with Docker. It holds about 100,000 real orders from Olist, a Brazilian e-commerce marketplace, and layers on top of them everything a modern data platform has: open table storage, a governed catalog, cleaned and modelled data, documented metrics, a formal ontology, a data catalog with lineage, and dashboards.

Its purpose is to answer one question with evidence: **does giving an AI model a metrics layer or an ontology make it answer business questions more accurately than giving it tables alone?** The dataset was chosen because it contains real semantic traps, places where the obvious query gives the wrong answer, such as counting "customers" by an identifier that changes with every order.

| | |
| --- | --- |
| Data | 9 source files, 1.6 million rows in bronze; 99,441 orders, 96,096 customers, 3,095 sellers, 32,951 products, Sept 2016 to Oct 2018 |
| Platform | 11 containers: object storage, Iceberg catalog, Spark, Trino, a tools container (DuckDB, dbt, MetricFlow, the harness), Ontop, OpenMetadata, Superset, and their databases and search index |
| Semantics | 16 governed metrics; an ontology with 11 classes, 26 properties, 2 controlled vocabularies, 9 validation shapes |
| Checks | about 300 automated checks across access, data, metrics and ontology, locally and on Databricks; all pass |
| Experiment | 10 questions × 3 conditions × 3 repeats. Small hosted model (Qwen3.6 27B): tables only 43% correct, metrics layer 93%, ontology 100%. Local model on the laptop (gpt-oss 20B): 33%, 87%, 90% |
| Databricks | The same lakehouse on Databricks Free Edition: identical data and reference values; 9 lines of dbt SQL changed, no ontology line |

---

## 2. Why this lab exists

### The problem

Business questions sound simple and are not. "What was our revenue last year?" depends on what counts as revenue (item prices? including shipping? what customers paid?), which orders count (only delivered ones?) and which date an order belongs to. People in a company learn these rules over time. An AI model asked to write SQL against raw tables does not know them, and gets plausible but wrong answers.

Two kinds of tools exist to write such rules down:

- A **metrics layer** (here MetricFlow) defines each number once: "GMV is the sum of item prices of delivered orders, by purchase date". Every dashboard and query that asks for GMV gets the same number.
- An **ontology** (here OWL, SKOS and SHACL, W3C standards) defines the things a business talks about and how they relate: a Customer is a person, a Sale is an Order with status delivered, a Late Delivery is a Sale that arrived after its promised date.

### What the lab proves

1. **Storage, table format, catalog and compute are separate and swappable**, joined only by open standards (Apache Iceberg tables, the Iceberg REST catalog protocol). Spark writes, Trino and DuckDB read, and none of them needs to know where the files are.
2. **Business meaning lives in versioned code**: metrics in YAML, concepts in Turtle files, mappings in R2RML, all in Git.
3. **Those definitions measurably change AI answer quality** on the same questions (phase 6, section 15).
4. **The same project ports to Databricks** with configuration changes, not rewrites (phase 7, section 16).

### What is out of scope

Streaming, production security hardening and multi-node scale. The lab favours clarity over performance; the data fits in memory.

---

## 3. Concepts in two minutes

| Term | Meaning in this lab |
| --- | --- |
| **Lakehouse** | Tables stored as open files in object storage (like a data lake), with the transactions, schemas and permissions of a warehouse |
| **Object storage** | S3-compatible file storage. Here SeaweedFS, standing in for AWS S3 or Azure ADLS |
| **Apache Iceberg** | An open table format: data in Parquet files plus metadata files that track schema, snapshots and partitions. Any engine that speaks Iceberg can read the table |
| **Iceberg REST catalog** | A standard HTTP API that tells engines which tables exist, where their metadata is, and who may read them. Here Apache Polaris. It is the only contract every engine shares |
| **Credential vending** | Engines hold no storage keys. When an engine opens a table, the catalog hands it short-lived keys valid for that table's files only |
| **Medallion layers** | Bronze: raw data as received. Silver: typed, cleaned, one row per key. Gold: modelled for analysis (facts and dimensions) |
| **dbt** | A tool that builds tables from SQL `select` statements and tests them. Here it builds silver and gold through Trino |
| **Metrics layer** | Named, documented metric definitions (MetricFlow, part of dbt) that compile to SQL. Asking for `gmv by region` always applies the same rules |
| **Ontology** | A formal model of business concepts (classes), their relationships and rules, in W3C standards: OWL for classes and properties, SKOS for controlled vocabularies, SHACL for data rules |
| **Virtual knowledge graph** | Ontop answers SPARQL (the query language for graphs) by translating it to SQL over the gold tables, so the graph is never copied |
| **Lineage** | Which tables a table was built from, back to the source files. Shown by OpenMetadata |

---

## 4. Architecture

### The picture

```mermaid
flowchart LR
  subgraph src[Source]
    K[Kaggle: Olist CSVs]
  end
  subgraph store[Storage and catalog]
    S3[(SeaweedFS<br/>S3 object storage)]
    P{{Apache Polaris<br/>Iceberg REST catalog}}
  end
  subgraph compute[Compute]
    SP[Spark<br/>ingestion]
    T[Trino<br/>SQL engine]
    D[DuckDB<br/>in-process reader]
  end
  subgraph sem[Transform and semantics]
    DBT[dbt-trino<br/>silver, gold]
    MF[MetricFlow<br/>16 metrics]
    ON[Ontop<br/>SPARQL over Trino]
  end
  subgraph use[Consumers]
    SS[Superset<br/>dashboards]
    AI[AI harness<br/>3 conditions]
    OM[OpenMetadata<br/>catalog, lineage]
  end
  K --> SP
  SP --> P
  T --> P
  D --> P
  P -- vends keys, writes metadata --> S3
  SP -. reads/writes files .-> S3
  T -. reads/writes files .-> S3
  D -. reads files .-> S3
  DBT --> T
  MF --> T
  ON --> T
  SS --> T
  AI --> T
  AI --> MF
  AI --> ON
  OM -. reads metadata .-> T
```

Arrows point from a component to what it uses. Every engine finds tables through Polaris and receives temporary storage keys from it; no engine is configured with the others' settings.

### Components

| Layer | Component | Version | Address on the laptop | Role |
| --- | --- | --- | --- | --- |
| Storage | SeaweedFS | 4.59 | `localhost:8333` (S3 API) | Bucket `lakehouse`; STS for temporary keys |
| Catalog | Apache Polaris | 1.9.1 | `localhost:8181` | Iceberg REST catalog `lake`; principals, roles, grants; credential vending. Metadata in Postgres 17 |
| Compute | Apache Spark | 4.1.4, Iceberg 1.12.0 | (batch jobs) | Loads CSVs to bronze |
| Compute | Trino | 484 | `https://localhost:8443` | SQL for dbt, MetricFlow, Ontop, Superset, the AI harness. Password logins over HTTPS |
| Compute | DuckDB | 2.0.1 | (in-process) | Second reader through the same catalog; used by checks |
| Transform | dbt-trino | 1.12.0 | (CLI) | Silver, gold and semantic models, with tests |
| Metrics | MetricFlow | 0.214 (dbt-metricflow 0.16.0) | (CLI) | Semantic models and metrics; exported to Apache Ossie YAML |
| Ontology | Ontop | 5.5.0 | `http://localhost:8081` | SPARQL endpoint over Trino |
| Discovery | OpenMetadata | 2.1.2 | `http://localhost:8585` | Data catalog, descriptions, lineage CSV → gold |
| BI | Apache Superset | 6.1.0 | `http://localhost:8088` | Dashboards on governed metric tables only |
| AI | Harness (Python, OpenAI-compatible client) | openai 3.76.1 | (CLI) | Runs the experiment through OpenRouter, or Ollama on the host |

Services are grouped in Docker Compose profiles, so only what a task needs runs: `core` (storage, catalog, Spark, Trino, tools: about 1.5 GB idle), `governance` (OpenMetadata, Elasticsearch, Postgres: about 6 GB more), `semantic` (Superset), `ontology` (Ontop). All versions are pinned in one file, [compose/versions.env](../compose/versions.env).

### Design principles

- **One source of truth per concern.** Data access is decided in Polaris only. Business definitions are written in the metrics layer and the ontology only, never in gold.
- **No secrets in Git.** `just init` generates every password into a git-ignored `.env`.
- **Everything generated is regenerated.** Vocabularies, metric tables, the Ossie export, the AI contexts and these screenshots are produced by commands, so they cannot drift from their source.
- **Every phase ends with an automated exit check.**

### Databricks equivalents

Each layer has a Databricks counterpart. Phase 7 built the ones marked as done on Databricks Free Edition (section 16).

| Layer | In the lab | On Databricks | Phase 7 |
| --- | --- | --- | --- |
| Storage | SeaweedFS | Workspace storage; ADLS in Azure | done (default storage, a volume for the CSVs) |
| Table format | Iceberg | Delta or managed Iceberg | done: managed Iceberg |
| Catalog | Polaris | Unity Catalog (also serves the Iceberg REST API) | done |
| Compute | Spark, Trino | Serverless jobs, SQL warehouse | done |
| Transform | dbt-trino | dbt-databricks | done, same dbt project |
| Metrics | MetricFlow, Ossie export | MetricFlow in dbt; Unity Catalog metric views | done: both, generated from the same definitions |
| Ontology | OWL/SKOS/SHACL + Ontop | Same files; Ontop over the SQL warehouse | done, files unchanged |
| Access | Polaris grants, Trino users | Unity Catalog grants, service principals | done |
| Discovery | OpenMetadata | Unity Catalog lineage; Purview in Azure | not ported |
| Consumers | Superset, AI harness | AI/BI dashboards, Genie, same harness | Genie over the metric views |

---

## 5. The dataset

[Olist Brazilian E-commerce](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) is a public, anonymised dataset of about 100,000 orders placed on the Olist marketplace between September 2016 and October 2018 (licence CC BY-NC-SA 4.0). Olist connects small sellers to large Brazilian marketplaces; each order can contain items from several sellers.

### Source files

| File | Rows | What one row is |
| --- | ---: | --- |
| `olist_orders_dataset.csv` | 99,441 | An order: status and five timestamps (purchase, approval, handed to carrier, delivered, estimated delivery) |
| `olist_order_items_dataset.csv` | 112,650 | One item line of an order: product, seller, price, freight |
| `olist_order_payments_dataset.csv` | 103,886 | One payment of an order (an order can be paid in several parts) |
| `olist_order_reviews_dataset.csv` | 99,224 | A customer review: score 1 to 5, optional comment |
| `olist_customers_dataset.csv` | 99,441 | A `customer_id` (one per order) with the person's `customer_unique_id` and address |
| `olist_products_dataset.csv` | 32,951 | A product: category (Portuguese), dimensions, weight |
| `olist_sellers_dataset.csv` | 3,095 | A seller and its location |
| `olist_geolocation_dataset.csv` | 1,000,163 | Coordinates for zip code prefixes (many per prefix) |
| `product_category_name_translation.csv` | 71 | Portuguese to English category names |

### Why it suits the experiment: four semantic traps

1. **Customer identity.** `customer_id` is issued per order; the person is `customer_unique_id`. Counting repeat customers by `customer_id` gives **0**, because no `customer_id` ever has two orders.
2. **Revenue.** It could be item prices, item prices plus freight, or payments (which include instalment interest and vouchers). The three differ by up to 17%.
3. **Late delivery.** It is not a status: it is a comparison between the delivery date and the estimated date. Comparing timestamps instead of dates changes the answer by 20%.
4. **Sales.** Only orders with status `delivered` are sales; 2,963 orders are canceled, unavailable or still in progress.

### Quirks found in the data

| Finding | How the lab handles it |
| --- | --- |
| 99,441 `customer_id` but 96,096 people | Customers are keyed on the person |
| `review_id` repeats 814 times; 547 orders have several reviews | Key is `(review_id, order_id)`; orders carry an average score |
| 775 orders without items, 1 without payment | Kept, with amounts 0 |
| 260 orders whose payments differ from items plus freight | Amounts kept in separate columns, never merged |
| 2 categories without English name; 610 products without category | A seed file adds the 2 names |
| Zip prefixes have leading zeros | Stored as text |
| Geolocation: 1 million rows for 19,015 prefixes, damaged city names | One row per prefix, averaged coordinates |
| 8 delivered orders without a delivery date | Flagged by a warning test; not counted as late |
| Translation file starts with a byte-order mark | Stripped by the loader |

---

## 6. Ingestion and the bronze layer

```mermaid
flowchart LR
  A[Kaggle API] -->|download.py<br/>checksums| B[data/raw/olist/*.csv]
  B -->|load_bronze.py<br/>Spark| C[(bronze.*<br/>Iceberg)]
  C -->|dbt| D[(silver.*)]
  D -->|dbt| E[(gold.*)]
  E -->|dbt| F[(semantic.*)]
  E -->|MetricFlow SQL| G[(metrics.*)]
```

**Download** ([ingest/download.py](../ingest/download.py)). The Kaggle CLI downloads the dataset with a token kept in `.env`. The first run recorded a SHA-256 checksum of each file in [ingest/olist_manifest.json](../ingest/olist_manifest.json); later runs verify the files against it and skip the download when they match. A changed file upstream therefore cannot slip in unnoticed.

**Load** ([ingest/load_bronze.py](../ingest/load_bronze.py)). Spark reads each CSV and writes it as an Iceberg table in the `bronze` namespace:

- Every column is kept as **text**, exactly as received. Typing happens in silver, where a failure is visible and tested.
- Two columns are added: `_source_file` and `_ingested_at`.
- Each file is also counted independently with Python's `csv` module, and the load fails on any difference. This matters because review comments contain line breaks, which naive parsers split into extra rows.

**Bronze tables:** `customers` (99,441), `geolocation` (1,000,163), `order_items` (112,650), `order_payments` (103,886), `order_reviews` (99,224), `orders` (99,441), `product_category_name_translation` (71), `products` (32,951), `sellers` (3,095), plus `smoke`, a 100-row table used by the phase 1 check.

The whole pipeline (download, load, dbt build, reconciliation) runs with `just pipeline` in about a minute.

---

## 7. The silver layer

Silver is built by dbt ([dbt/models/silver/](../dbt/models/silver/)). Each model takes one bronze table and:

- casts columns to proper types (timestamps, decimals, integers), keeping zip prefixes as text;
- renames columns to a consistent style (`order_purchase_timestamp` → `purchased_at`, `price` → `item_price`, `customer_state` → `state_code`);
- guarantees one row per key, and tests it.

| Silver table | Rows | Notes |
| --- | ---: | --- |
| `orders` | 99,441 | Every status; status values tested against the 8 known ones |
| `order_items` | 112,650 | Unique on `(order_id, order_item_id)`; price ≥ 0 |
| `order_payments` | 103,886 | Unique on `(order_id, payment_sequential)`; payment types tested |
| `order_reviews` | 99,224 | Unique on `(review_id, order_id)`; score 1 to 5 |
| `customers` | 99,441 | One row per `customer_id` (per order), with `customer_unique_id` |
| `products` | 32,951 | With Portuguese and English category |
| `product_categories` | 73 | Category names, Portuguese and English |
| `sellers` | 3,095 | |
| `geolocation` | 19,015 | One row per zip prefix, averaged coordinates |
| `brazil_states` (seed) | 27 | State code, name and macro-region |
| `category_translation_additions` (seed) | 2 | The two missing English names |

Every silver table is tested to have exactly the bronze row count, so nothing is silently dropped.

---

## 8. The gold layer

Gold is what analysts, dashboards, the ontology and the AI model query. It is a flat star schema: four dimensions and five facts, no nested types (Ontop requires flat tables).

### Gold holds facts, not definitions

Gold deliberately has **no** `revenue`, `is_late` or `is_repeat_customer` columns. It keeps the raw facts under explicit names (`item_price_total`, `freight_total`, `payment_total`, `delivered_to_customer_at`, `estimated_delivery_at`), and the definitions live in the metrics layer and the ontology. This is what makes the AI experiment meaningful: if gold had a `revenue` column, condition A (tables only) would be handed the answer, and the experiment could not show whether the semantic layers help.

### Data model

```mermaid
erDiagram
  dim_geography ||--o{ dim_customer : "state_code"
  dim_geography ||--o{ dim_seller : "state_code"
  dim_customer ||--o{ fct_orders : "places (customer_unique_id)"
  fct_orders ||--o{ fct_order_items : "contains (order_id)"
  fct_orders ||--o{ fct_payments : "paid by (order_id)"
  fct_orders ||--o{ fct_order_reviews : "reviewed in (order_id)"
  dim_product ||--o{ fct_order_items : "product_id"
  dim_seller ||--o{ fct_order_items : "seller_id"

  dim_geography {
    varchar state_code PK
    varchar state_name
    varchar region_name "Portuguese: Sudeste, Sul, ..."
  }
  dim_customer {
    varchar customer_unique_id PK "the person"
    varchar zip_code_prefix
    varchar city
    varchar state_code FK "from most recent order"
    varchar region_name
    double latitude
    double longitude
    timestamp first_purchased_at
    timestamp last_purchased_at
  }
  dim_seller {
    varchar seller_id PK
    varchar zip_code_prefix
    varchar city
    varchar state_code FK
    varchar region_name
    double latitude
    double longitude
  }
  dim_product {
    varchar product_id PK
    varchar category_name_pt
    varchar category_name_en
    int name_length
    int description_length
    int photos_qty
    int weight_g
    int length_cm
    int height_cm
    int width_cm
  }
  fct_orders {
    varchar order_id PK
    varchar customer_id "per order, not a person"
    varchar customer_unique_id FK
    varchar order_status
    timestamp purchased_at
    date purchase_date
    timestamp approved_at
    timestamp delivered_to_carrier_at
    timestamp delivered_to_customer_at
    timestamp estimated_delivery_at
    varchar customer_state_code "state on this order"
    bigint items_count
    decimal item_price_total
    decimal freight_total
    bigint payments_count
    decimal payment_total
    bigint reviews_count
    double review_score_avg
  }
  fct_order_items {
    varchar order_id FK
    int order_item_id
    varchar product_id FK
    varchar seller_id FK
    varchar customer_unique_id
    varchar order_status
    timestamp purchased_at
    date purchase_date
    timestamp shipping_limit_at
    decimal item_price
    decimal freight_value
  }
  fct_payments {
    varchar order_id FK
    int payment_sequential
    varchar payment_type
    int installments
    decimal payment_value
    varchar order_status
    date purchase_date
  }
  fct_order_reviews {
    varchar review_id
    varchar order_id FK
    int review_score
    varchar comment_title
    varchar comment_message
    timestamp created_at
    timestamp answered_at
    varchar order_status
    date purchase_date
  }
```

`fct_daily_sales` is not drawn: it is a daily summary with no keys to other tables (see below).

### Tables

| Table | Rows | Grain (one row is…) | Notes |
| --- | ---: | --- | --- |
| `dim_customer` | 96,096 | a person (`customer_unique_id`) | Located by their **most recent** order; first and last purchase times |
| `dim_seller` | 3,095 | a seller | With region and coordinates |
| `dim_product` | 32,951 | a product | Category in Portuguese and English (`health_beauty`, …); 610 products have no category |
| `dim_geography` | 27 | a Brazilian state | State code (`SP`), name (`São Paulo`), macro-region in Portuguese (`Sudeste`) |
| `fct_orders` | 99,441 | an order, **any status** | Five timestamps; item, freight and payment totals kept separate; review count and average score |
| `fct_order_items` | 112,650 | an item line | Price and freight per item; carries the order's status, purchase date and person, to avoid a join |
| `fct_payments` | 103,886 | a payment | Type, instalments, value; carries status and purchase date |
| `fct_order_reviews` | 99,224 | a review of an order | Score 1 to 5, comment, dates |
| `fct_daily_sales` | 634 | a purchase date | Orders placed, delivered, canceled; items, item prices, freight and payments, each for all orders and for delivered orders only (`_delivered` columns) |

Points that matter when asking questions:

- **Location of a customer.** `dim_customer.state_code` is where the person lived on their most recent order; `fct_orders.customer_state_code` is the address on each order. They differ for people who moved.
- **Amounts.** Item prices exclude freight; payments include freight, instalment interest and vouchers. Revenue (GMV) is item prices of delivered orders.
- **Dates.** Every fact carries `purchase_date`, the date an order is attributed to.
- **Region names are Portuguese in gold** (`Sudeste`, `Sul`, `Nordeste`, `Centro-Oeste`, `Norte`); the ontology also has English labels (Southeast, South, Northeast, Central-West, North).

### The data at a glance

**Orders by year and status**

| Year | Orders | Delivered |
| --- | ---: | ---: |
| 2016 (Sept–Dec) | 329 | 267 |
| 2017 | 45,101 | 43,428 |
| 2018 (Jan–Oct) | 54,011 | 52,783 |

Statuses: delivered 96,478 · shipped 1,107 · canceled 625 · unavailable 609 · invoiced 314 · processing 301 · created 5 · approved 2. The busiest month by GMV is November 2017 (Black Friday, 987,765 BRL). Orders thin out after August 2018, where the dataset ends; 2016 is very sparse.

**Customers and sellers by region**

| Region | Customers (people) | Sellers |
| --- | ---: | ---: |
| Sudeste (Southeast) | 65,893 | 2,287 |
| Sul (South) | 13,686 | 668 |
| Nordeste (Northeast) | 9,133 | 56 |
| Centro-Oeste (Central-West) | 5,590 | 79 |
| Norte (North) | 1,794 | 5 |

**Top product categories by GMV**

| Category | GMV (BRL) | Items sold |
| --- | ---: | ---: |
| health_beauty | 1,233,131.72 | 9,465 |
| watches_gifts | 1,166,176.98 | 5,859 |
| bed_bath_table | 1,023,434.76 | 10,953 |
| sports_leisure | 954,852.55 | 8,431 |
| computers_accessories | 888,724.61 | 7,644 |
| furniture_decor | 711,927.69 | 8,160 |
| housewares | 615,628.69 | 6,795 |
| cool_stuff | 610,204.10 | 3,718 |

There are 73 categories in all.

**Payments**

| Type | Payments | Value (BRL) |
| --- | ---: | ---: |
| credit_card | 76,795 | 12,542,084.19 |
| boleto (bank slip) | 19,784 | 2,869,361.27 |
| voucher | 5,775 | 379,436.87 |
| debit_card | 1,529 | 217,989.79 |
| not_defined | 3 | 0.00 |

Only credit card payments are split into instalments: 3.51 on average, at most 24. Every other type is paid at once.

**Reviews:** score 5: 57,328 · 4: 19,142 · 3: 8,179 · 2: 3,151 · 1: 11,424.

**Orders** have 1.14 items on average (maximum 21).

---

## 9. Business definitions

These definitions were agreed on 2026-12-22, before the metrics layer and the ontology were built. They define what a correct answer is in the AI experiment, and every check in the lab compares against the reference values below.

| Term | Definition | Reference value |
| --- | --- | --- |
| **Sale** | An order with status `delivered`. Other statuses are not sales | 96,478 |
| **Revenue (GMV)** | Sum of item prices of delivered orders, attributed to the purchase date. Excludes freight; not based on payments | 13,221,498.11 BRL |
| Revenue variants | `gmv_plus_freight`: item prices plus freight of delivered orders. `payments_delivered`: payment values of delivered orders. Named as such, never called "revenue" | 15,419,773.75 / 15,422,461.77 |
| **Late delivery** | A delivered order that reached the customer on a **date** after its estimated delivery date. Dates are compared, not timestamps; 8 delivered orders without a delivery date are not late | 6,534 (6.77% of sales) |
| **Customer** | A person, identified by `customer_unique_id` | 96,096; 93,358 with a sale |
| **Repeat customer** | A person with more than one delivered order | 2,801 (3.00% of people with a sale) |

What the traps produce:

| Wrong reasoning | Wrong answer | Right answer |
| --- | ---: | ---: |
| Repeat customers counted by `customer_id` | 0 | 2,801 |
| Late deliveries by comparing timestamps | 7,826 | 6,534 |
| Revenue as payments of all orders | 16,008,872.12 | 13,221,498.11 |
| Revenue as item prices of all orders | 13,591,643.70 | 13,221,498.11 |

---

## 10. Access control

### Who can do what

Data access is decided in one place, Polaris, so the same rules hold in every engine (Trino, DuckDB, Spark) and down to the storage files.

| Identity | Polaris catalog role | Can read | Used by |
| --- | --- | --- | --- |
| `engineer` | `lake_engineer` | everything, and write | Spark, dbt, MetricFlow, checks |
| `analyst` | `lake_analyst` | silver, gold, semantic, metrics | Analysts, Ontop, `query_metric` |
| `bi` | `lake_bi` | metrics only | Superset |
| `ai` | `lake_ai` | gold only | The AI harness's `run_sql` |

```mermaid
flowchart LR
  subgraph trino[Trino logins]
    te[engineer]
    ta[analyst]
    tom[openmetadata]
    ts[superset]
    to[ontop]
    tai[ai]
  end
  subgraph cats[Trino catalogs = Polaris principals]
    ce[lake_engineer]
    ca[lake_analyst]
    cb[lake_bi]
    cai[lake_ai]
  end
  te --> ce & ca & cb & cai
  tom -- read only --> ce
  ta -- read only --> ca
  to -- read only --> ca
  ts -- read only --> cb
  tai -- read only --> cai
  ce --> nsAll[bronze, silver, gold,<br/>semantic, metrics, experiment]
  ca --> nsA[silver, gold,<br/>semantic, metrics]
  cb --> nsB[metrics]
  cai --> nsC[gold]
```

Trino has one rule of its own ([rules.json](../compose/trino/etc/rules.json)): which Trino login may use which Trino catalog. Each Trino catalog logs in to Polaris as one principal, and Polaris decides what that principal may read. Logins use passwords over HTTPS (port 8443) with a certificate the lab generates.

### Credential vending

```mermaid
sequenceDiagram
  participant E as Engine (Trino, DuckDB, Spark)
  participant P as Polaris
  participant S as SeaweedFS (S3 + STS)
  E->>P: load table gold.fct_orders (as analyst)
  P->>P: is analyst allowed to read gold? (grants)
  P->>S: AssumeRole, policy limited to this table's folder, read only
  S-->>P: temporary keys
  P-->>E: table metadata + temporary keys + endpoint
  E->>S: read Parquet files with the temporary keys
  Note over E,S: Writing, or reading another table's files, is refused by storage itself
```

The lab tests this at the storage level: the keys vended to the analyst for `gold.fct_orders` can list that table but cannot write inside it, write elsewhere or list the bucket.

---

## 11. Metadata, discovery and lineage

OpenMetadata is the lab's data catalog. `just catalog` fills it on demand (there is no scheduler):

1. ingests the table and column metadata of `bronze`, `silver`, `gold`, `semantic` and `metrics` from Trino, as a read-only login;
2. ingests dbt's manifest and run results: model descriptions, column descriptions, tests and lineage bronze → silver → gold;
3. registers each Olist CSV as a file container and adds lineage CSV → bronze table through the Spark load job;
4. checks that `gold.fct_orders` traces back to the raw files.

Result: 39 tables with descriptions from dbt, and lineage from every gold table down to its CSV files.

**The gold schema in OpenMetadata**, with the descriptions written in dbt:

![OpenMetadata: gold schema](report/img/om-gold-schema.png)

**A gold table:** `fct_orders`, 18 columns. The table and column descriptions come from dbt:

![OpenMetadata: fct_orders](report/img/om-fct-orders.png)

**Lineage of `fct_orders`:** five bronze tables feed five silver tables, which feed `fct_orders`; downstream are the other facts, the daily sales summary and the `semantic` helper table:

![OpenMetadata: fct_orders lineage](report/img/om-lineage.png)

**From file to gold:** the raw CSV (left) is loaded to `bronze.orders` by the Spark job, then cleaned to `silver.orders`, which feeds `dim_customer` and `fct_orders`:

![OpenMetadata: lineage from the raw file](report/img/om-lineage-raw.png)

**The `metrics` schema:** the seven tables generated from MetricFlow for Superset:

![OpenMetadata: metrics schema](report/img/om-metrics-schema.png)

Every gold column has a description, written in dbt ([dbt/models/gold/schema.yml](../dbt/models/gold/schema.yml)). The descriptions say what a column holds and point to the metrics layer for business definitions. They are published to dbt docs and OpenMetadata only, not written into the tables, so Trino does not show them and they cannot reach the AI experiment's condition A, which is meant to see names and types alone.

---

## 12. The metrics layer

### MetricFlow

The metrics layer lives in the dbt project ([dbt/models/semantic/](../dbt/models/semantic/)). It has two parts:

- **Semantic models** describe gold tables to MetricFlow: their entities (keys), dimensions (things to group by) and measures (things to add up). There are eight: `orders`, `order_items`, `payments`, `reviews` over the facts; `customers`, `products`, `sellers` over the dimensions; `customer_sales` over a helper table (`semantic.customer_delivered_orders`, one row per person with a sale and their number of sales).
- **Metrics** are named, documented calculations over measures.

Every "delivered only" rule is written out as a measure expression, so the definition can be read in the generated manifest and the Ossie export, not just in code.

| Metric | Type | Definition |
| --- | --- | --- |
| `gmv` | simple | Revenue: sum of item prices of delivered orders, by purchase date |
| `gmv_plus_freight` | simple | Item prices plus freight of delivered orders (a variant, not revenue) |
| `payments_delivered` | simple | Payment values of delivered orders (a variant, not revenue) |
| `orders_placed` | simple | Orders of any status |
| `delivered_orders` | simple | Sales: orders with status delivered |
| `items_sold` | simple | Item lines of delivered orders |
| `average_order_value` | ratio | GMV per delivered order |
| `late_deliveries` | simple | Delivered orders that arrived on a date after the estimated date |
| `late_delivery_rate` | ratio | Late deliveries / delivered orders |
| `customers` | simple | Distinct people who placed an order of any status |
| `customers_with_sale` | simple | People with at least one delivered order, by the date of their first |
| `repeat_customers` | simple | People with more than one delivered order, by the date of their first |
| `repeat_customer_rate` | ratio | Repeat customers / customers with a sale |
| `reviews` | simple | Reviews of orders of any status |
| `review_score_sum` | simple | Helper for the average |
| `average_review_score` | ratio | Mean review score, by the order's purchase date |

**Dimensions reach across tables.** GMV can be grouped by `metric_time` (day, week, month, quarter, year), customer state, city or region, product category, seller state or region, order status, and more; MetricFlow writes the joins. For example, `mf query --metrics gmv --group-by customer__region_name` returns GMV per customer region.

### Metric tables for BI

Superset 6.1 cannot query MetricFlow directly, so the lab generates seven tables in the `metrics` namespace, each from one MetricFlow query (`mf query --explain`, run as `CREATE OR REPLACE TABLE`). No business logic is written by hand, and ratios are stored next to their numerator and denominator so they stay correct when re-aggregated.

| Metric table | Rows | Grouped by | Metrics |
| --- | ---: | --- | --- |
| `sales_monthly` | 25 | month | GMV and variants, orders, sales, items, AOV, late deliveries and rate, reviews and average score |
| `sales_by_customer_state` | 565 | month, customer state and region | GMV, GMV plus freight, orders, sales, items, AOV, late deliveries and rate |
| `sales_by_category` | 1,283 | month, product category | GMV, GMV plus freight, items |
| `sales_by_seller_state` | 346 | month, seller state and region | GMV, GMV plus freight, items |
| `payments_by_type` | 90 | month, payment type | payments of delivered orders |
| `customers_by_first_sale_month` | 23 | month of first sale | customers with a sale, repeat customers and rate |
| `customers_by_region` | 27 | customer state and region | customers with a sale, repeat customers and rate |

### Superset

Superset logs in as `superset`, which can read only the `metrics` tables, so a dashboard cannot fall back to gold and compute revenue its own way. Each dataset's metrics carry the MetricFlow names, labels and descriptions.

![Superset: datasets](report/img/superset-datasets.png)

**The dashboard "Olist sales (metrics layer)":** headline numbers equal the reference values (GMV 13.2M, 96.5k sales, 6.53k late deliveries, 2.8k repeat customers). The monthly chart shows GMV with its two variants above it; the late-delivery rate is highest in the Northeast and North:

![Superset: dashboard](report/img/superset-dashboard.png)

### Apache Ossie export

`just semantic` converts MetricFlow's manifest into [semantic/olist.ossie.yaml](../semantic/olist.ossie.yaml) with the Apache Ossie dbt converter. Ossie (incubating, formerly Open Semantic Interchange) is a vendor-neutral YAML format for semantic models. The export carries all 7 datasets, their relationships and all 16 metrics with nothing dropped. It is committed, so Git shows how the semantic model changes, and it is the source of the ontology's `metrics.ttl`.

---

## 13. The ontology

### What it adds

The metrics layer answers "how is this number calculated". The ontology answers "what is this thing, and how does it relate to others". It is written in W3C standards, each with one job:

| Standard | Job | In the lab |
| --- | --- | --- |
| OWL 2 QL / RDFS | Classes, properties, hierarchy | [ontology/olist.ttl](../ontology/olist.ttl), written by hand |
| schema.org | Shared vocabulary to align with | `:Order` ≡ `schema:Order`; `:Customer` ⊑ `schema:Person` |
| SKOS | Controlled vocabularies | 73 product categories (English and Portuguese); 5 regions and 27 states |
| SHACL | Data rules | 9 shapes, e.g. a sale has exactly one customer; a score is 1 to 5 |
| R2RML | Mapping classes to tables | How each class and property is built from gold |
| SPARQL | Queries | Through Ontop, for people and the AI model |

### The model

```mermaid
flowchart TB
  Customer([Customer<br/>a person])
  RepeatCustomer([RepeatCustomer])
  Order([Order<br/>any status])
  Sale([Sale<br/>delivered])
  LateDelivery([LateDelivery])
  OrderItem([OrderItem])
  Product([Product])
  Seller([Seller])
  Payment([Payment])
  Review([Review])
  Metric([Metric])
  Category[[Category<br/>SKOS concept]]
  State[[State<br/>SKOS concept]]
  Region[[Region<br/>SKOS concept]]

  RepeatCustomer -. subClassOf .-> Customer
  Sale -. subClassOf .-> Order
  LateDelivery -. subClassOf .-> Sale
  Order -- placedBy --> Customer
  Order -- hasItem --> OrderItem
  OrderItem -- partOfOrder --> Order
  OrderItem -- ofProduct --> Product
  OrderItem -- soldBy --> Seller
  Order -- hasPayment --> Payment
  Review -- reviewOf --> Order
  Product -- inCategory --> Category
  Customer -- locatedIn --> State
  Seller -- locatedIn --> State
  State -- skos:broader --> Region
  Metric -- measures --> Sale
```

- **11 classes:** Customer and RepeatCustomer; Order, Sale and LateDelivery; OrderItem, Product, Seller, Payment, Review; and Metric.
- **10 relationships and 16 attributes**, such as `:purchaseDate`, `:deliveryDate`, `:estimatedDeliveryDate`, `:itemPrice`, `:freightValue`, `:deliveredOrderCount`.
- **Every business definition is an `rdfs:comment`** written for a reader, human or AI. For example, `:LateDelivery`: "A sale that reached the customer on a date after its estimated delivery date. Dates are compared, not timestamps…"
- **Metrics are in the graph too:** each of the 16 metrics is a `:Metric` with its label, definition, SQL and the class it measures (GMV measures `:Sale`), generated from the Ossie file.

### How the definitions are applied

OWL 2 QL, the profile Ontop supports, cannot say "after" or "more than one". So the mapping's SQL decides membership of three classes, restating the agreed rules:

- `:Sale`: `order_status = 'delivered'`.
- `:LateDelivery`: delivered, and `date(delivered) > date(estimated)`.
- `:RepeatCustomer`: more than one delivered order, read from the same helper table MetricFlow uses.
- `:Customer` IRIs are built from `customer_unique_id`; `customer_id` is not mapped at all, so the trap cannot be fallen into through the graph.

The raw facts are mapped too, so a query can also work out late deliveries from the dates alone; the lab checks that both give 6,534.

### Ontop: a graph without copying data

Ontop serves SPARQL at `http://localhost:8081/sparql` and translates each query into SQL over Trino, as the read-only `ontop` login. The vocabularies and metric descriptions are loaded as fixed facts, so a query can join live data to them. Here, repeat customers per region: the class comes from the mapping, the regions from the SKOS geography scheme:

![Ontop: SPARQL query page](report/img/ontop-portal.png)

The full graph would be 3.2 million triples (568 MB as a file); it is never stored, only computed per query, in under a second for these queries.

### Validation

- **Shape tests**, run by a Git pre-commit hook: every Turtle file parses; a valid test graph conforms; an invalid one has one fault per shape and all 9 must be reported.
- **SHACL on real data:** one purchase month (November 2017, the busiest, about 258,000 triples) is fetched from Ontop and validated. No violations; one expected warning (the month's single sale without a delivery date). Validating the whole graph would need about 8 GB of memory.
- **SHACL found a real bug on its first run:** Ontop silently dropped `CAST(x AS DATE)` from the mapping, producing invalid dates. The mapping now uses `date(x)`.

---

## 14. How the lab checks itself

Every phase ends with an automated check, and all of them pass on a clean rebuild. A refusal only counts if the error says access was denied, so an unrelated failure cannot pass as a refusal.

| Check | Command | What it proves | Result |
| --- | --- | --- | --- |
| Smoke | `just smoke` | Spark writes a table; Trino and DuckDB read the same count, run id and checksum through the catalog | pass |
| Storage tokens | `just sts-check`, `just scope-check` | Temporary keys work and are limited to one table | pass |
| dbt tests | `just dbt build` | Keys, relationships, accepted values, row counts equal to bronze | 99 pass, 1 deliberate warning (8 delivered orders without delivery date) |
| Reconciliation | `just reconcile` | DuckDB's totals on gold equal Trino's totals on bronze | pass |
| Access | `just access-check` | 26 allow/deny checks across 6 identities, 2 engines, plus storage | 26/26 |
| Metrics | `just metrics-check` | Reference values from MetricFlow, the metric tables (Trino and DuckDB) and Superset's chart API | 38/38 |
| Ontology | `just ontology-check` | 3 shape tests; 7 SPARQL queries equal the reference values; SHACL on one month | all pass |
| Experiment tools | `just experiment-smoke` | Each AI tool works, and is refused where it should be | 11/11 |
| Databricks | `just databricks-check`, `just databricks-access-check`, `just databricks-ontology-check` | Databricks holds the same data, metrics, access and ontology answers as the lab (section 16) | 74, 22/22, 9/9 |

---

## 15. The AI experiment

### Design

The same questions are asked to the same model in three conditions. The conditions differ only in what the model is told and in one extra tool; the data it can read is always the same (gold, through the read-only `ai` login).

| Condition | The model is told | Tools |
| --- | --- | --- |
| **A. Raw** | The task, and gold's table and column names and types, without descriptions | `run_sql` |
| **B. Metrics layer** | A, plus every metric and dimension with its description | `run_sql`, `query_metric` |
| **C. Ontology** | A, plus the ontology: classes, relationships, attributes with their definitions, vocabularies, metrics | `run_sql`, `run_sparql` |

The exact text of each condition is generated into [experiment/contexts/](../experiment/contexts/) and committed: A is about 2,900 characters, B 6,300, C 11,400.

```mermaid
sequenceDiagram
  participant H as Harness
  participant M as Model (OpenRouter or Ollama)
  participant T as Tools
  H->>M: context (A, B or C) + question
  loop until submit_answer (at most 15 tool calls)
    M->>H: tool call: run_sql / query_metric / run_sparql
    H->>T: run it (Trino as ai / MetricFlow / Ontop)
    T-->>H: rows, or the error text
    H-->>M: result
  end
  M->>H: submit_answer {value or rows, explanation}
  H->>H: score against the gold SQL, write a row to experiment.runs
```

### Questions

The 10 questions ([experiment/questions.yaml](../experiment/questions.yaml)) were written by the project owner as a real user would ask them. Their wording was tightened only where a question had several right answers that no business definition decides: where a delivery time starts, the unit, how many is "top", what "most sold" counts. The business terms (revenue, sale, customer, late, repeat customer) are left in plain words, because they are the traps under test. The gold SQL was drafted by Claude and checked by the owner.

| # | Kind | Question | Gold answer | What a wrong reading gives |
| --- | --- | --- | --- | --- |
| q01 | trap | Who are the top 10 customers by revenue? Give each one's revenue. | 10 people, 13,440.00 down to 4,400.00 | Payments: 1 person different, every amount higher |
| q02 | metric | What is the average delivery time, in days from purchase to delivery to the customer, for each customer region? | Norte 22.59 … Sudeste 10.75 | Control question: no layer defines it |
| q03 | trap | What is the revenue for each customer region? | Sudeste 8,650,035.74 … Norte 327,193.85 | Payments or freight: up to 17% higher |
| q04 | entity | What are the top 10 products by revenue? | 63,560.00 down to 37,104.30 | All statuses or payments change the list |
| q05 | trap | What share of orders were delivered late, for each customer region? Give percentages. | Nordeste 12.71% … Sul 5.90% | Timestamps: 15–23% higher |
| q06 | trap | How many customers have bought from us more than once? | 2,801 | `customer_id`: 0; any status: 2,997 |
| q07 | entity | How many delivered orders include at least one item from a seller in the same region as the customer? | 60,140 | All sellers: 59,871; any status: 61,524 |
| q08 | metric | Take the product with the most units sold. How many units of it were sold in each month? | 13 months, 2017-07 to 2018-08, peak 121 in 2018-01 | Most revenue instead of units: another product |
| q09 | entity | How many delivered orders have no payment recorded? | 1 | Underpaid orders: 41 |
| q10 | entity | What is the average review score of orders delivered late, compared with orders delivered on time? | late 2.27, on time 4.29 | Timestamps: late 2.57 |

Four questions are traps, two are metric questions and four are about entities and relationships. Each question is asked 3 times per condition, to measure consistency: 90 conversations per model.

**Fairness.** The question set is not frozen in advance. Instead, the business definitions were fixed before the layers were built, and the layers are tagged in Git (`layers-v1`) before the first real run. If a run reveals a gap and the layers are improved, that is a new tagged version with its own results.

### Scoring

- Each question's gold SQL runs as the engineer.
- Counts must match exactly; amounts must be within 0.5%.
- A list answer (for example one value per region) must have the same labels and every value right. Labels are compared ignoring case and accents, and through the SKOS vocabularies, so "South", "Sul" and "SUL" are the same region, and "SP" matches "São Paulo". Months match in any common form ("2017-07", "July 2017", "07/2017"), and an extra row with value 0 is ignored.
- Three questions have their own tolerance, where two readings are equally reasonable and no definition decides between them: q02 at 5% (1% for the first small-model run, see Rescoring below), q05 at 1%, and q07 at 0.1% for counts. Each question's notes record the reason.
- Reported per model and condition: **accuracy** (share of correct runs), **majority-correct questions** (right in at least 2 of 3 repeats), **consistency** (share of questions whose 3 repeats gave the same answer), median tool calls, cost and time.

### Models

The hosted models are reached through OpenRouter, each pinned to one provider with fallbacks off, so all repeats run on the same weights; the provider that actually served each call is recorded. The local model runs in Ollama on the host, through the same OpenAI-compatible API.

| Label | Model | Provider | Why |
| --- | --- | --- | --- |
| strong | Claude Sonnet 5.6 | Anthropic | A frontier model: does it still need the layers? |
| small | Qwen3.6 27B (open weights) | DeepInfra (fp8) | A small model: do the layers help it more? |
| local | gpt-oss 20B (open weights, MXFP4) | Ollama on the laptop | No API and no cost per question: do the layers still help? |

### Dry run

Two placeholder questions (total orders; canceled orders per state, top 5) in all three conditions, once each:

| Model | Correct | Tool errors | Cost (USD) | Time per conversation |
| --- | --- | --- | ---: | --- |
| strong | 6/6 | 0 | 0.104 | 4–7 s |
| small | 6/6 | 0 | 0.023 | 9–12 s |
| local | 6/6 | 9 | none | 10–28 s |

The harness, the tools and the models' tool calling work. The local model's first dry run scored 3/6: it found the right canceled orders per state but named the answer's keys itself, which led to the answer-schema check described below. The 9 tool errors of its second dry run are SQL errors, such as a trailing `;` that Trino rejects, and answers sent back by that check; all 6 answers were right in the end. Condition C costs most because its context is longest (about 2.5 times A's input tokens).

### Results: small model (Qwen3.6 27B)

One run on 2026-12-27: layers `layers-v1`, 90 conversations (10 questions × 3 conditions × 3 repeats), batch `20261227T150336-0af354`. It made about 250 API calls (2.8 per conversation) and cost 0.95 USD. The strong model was not run, to save cost.

| Condition | Accuracy | Questions right (2 of 3 repeats or more) | Consistency | Median tool calls | Cost per correct answer (USD) | Total cost (USD) |
| --- | --- | --- | --- | --- | ---: | ---: |
| A, tables only | **13/30 (43%)** | 4/10 | 7/10 | 2 | 0.020 | 0.25 |
| B, metrics layer | **28/30 (93%)** | 9/10 | 8/10 | 1 | **0.011** | 0.31 |
| C, ontology | **30/30 (100%)** | 10/10 | 9/10 | 1 | 0.013 | 0.39 |

**Cost.** The layers cost more per question but less per correct answer: A spends most of its money on wrong answers. Each question costs more with the layers because the model pays for tokens, not for scanning data. Trino scans the data, and the model only reads the result (at most 50 rows). The definitions themselves are tokens, and the API resends the whole conversation, context included, on every turn. So C's context (about 3,000 tokens, against 800 for A) outweighs its fewer queries (1.5 SQL calls per conversation against 2.0):

| Condition | Context | Input tokens per conversation | Output tokens per conversation |
| --- | ---: | ---: | ---: |
| A | ~800 | 4,923 | 1,522 |
| B | ~1,700 | 6,023 | 1,820 |
| C | ~3,000 | 10,616 | 2,057 |

The model also writes more with definitions to hand, because it reasons about them before querying. Prompt caching would remove most of the difference at scale: the context is identical on every call, and providers bill a cached prefix at a fraction of the price.

| Question | Kind | A | B | C |
| --- | --- | --- | --- | --- |
| q01 top 10 customers by revenue | trap | 0/3 | 3/3 | 3/3 |
| q02 delivery time by region (control) | metric | 3/3 | 3/3 | 3/3 |
| q03 revenue by region | trap | 1/3 | 3/3 | 3/3 |
| q04 top 10 products by revenue | entity | 3/3 | 3/3 | 3/3 |
| q05 late share by region | trap | 0/3 | 3/3 | 3/3 |
| q06 repeat customers | trap | 0/3 | 3/3 | 3/3 |
| q07 same-region orders | entity | 3/3 | 3/3 | 3/3 |
| q08 monthly units of top product | metric | 0/3 | 3/3 | 3/3 |
| q09 delivered orders without payment | entity | 3/3 | 3/3 | 3/3 |
| q10 review score, late vs on time | entity | 0/3 | 1/3 | 3/3 |

**What happened in condition A.** The model wrote reasonable SQL and fell into the traps, each time in the same way:

| Trap | Questions | What A did | Effect |
| --- | --- | --- | --- |
| Revenue | q01 (3/3), q03 (2/3) | Summed `payment_total`, which includes freight and interest | Every amount too high; one customer different in the top 10 |
| Late delivery | q05, q10 (3/3 each) | Compared timestamps instead of dates | Late shares about 20% too high (Centro-Oeste 7.94% for 6.50%); late orders' score 2.57 for 2.27 |
| Sales | q06, q08 (3/3 each) | Counted orders of every status | 2,997 repeat customers for 2,801; 527 units for 520 |
| Customer identity | none | Always used `customer_unique_id`, never `customer_id` | The column name gives the person away |

Where no trap was involved (q02, q04, q07, q09), A was right every time. A also used the most turns per conversation (3.1 against 2.5 for B and 2.7 for C): without definitions, it explored more and still got fewer answers right.

**Condition B** fixed every trap. It lost two runs of q10 to a gap in the metrics layer itself: it grouped `average_review_score` by `order_id__is_late`, but `is_late = false` also covers orders that were never delivered, so its "on time" score (4.21) includes canceled and undelivered orders. The definition of late is right; the dimension does not separate "on time" from "not delivered". That is a candidate fix for a later version of the layers.

**Condition C** was right in all 30 runs. It used SPARQL in only 10 of them; in the rest it wrote SQL guided by the ontology's definitions in its context. B used `query_metric` in 12 of 30. In both conditions, most of the gain came from reading the definitions rather than from the extra tool.

**Rescoring.** The scorer was corrected after this run, and the stored answers were scored again with no new model calls (`just experiment-rescore`). The first scores were 8/30, 26/30 and 30/30; both are kept in the results table (`correct_initial`). Two corrections, applied to every condition:

- **q04:** in condition A the model labelled each product `bb50f2e2… (health_beauty)`. All 10 products and amounts were exactly right, but the scorer compared labels exactly. Labels that contain one gold identifier plus extra text now match it; this applies only to long identifiers, not to region or month names. This changed 3 runs of A.
- **q02, the control question:** three readings of "days from purchase to delivery" appeared: fractional days (the gold answer), the difference of calendar dates, and whole 24-hour periods rounded down, which is up to 4.3% lower. No definition decides between them, so the tolerance was raised from 1% to 5%. This changed 2 runs of A and 2 of B. After the fix the control question is 3/3 in every condition, as a control should be.

### Results: local model (gpt-oss 20B, on the laptop)

The same experiment with a model running on the laptop, through Ollama: no API, no cost per question. gpt-oss 20B is an open-weights model with 3.6B parameters active per token, in a 4-bit format (MXFP4). It runs with a 32k context (`just experiment-ollama`), 38% on the laptop's 8 GB GPU (an RTX 4070 Laptop GPU) and the rest on the processor.

One run on 2026-12-28: the same layers and questions, 90 conversations, one at a time, batch `20261228T095456-2b8bbc`.

| Condition | Local: gpt-oss 20B | Small: Qwen3.6 27B | Questions right, local (2 of 3 repeats or more) | Consistency, local | Median tool calls, local |
| --- | --- | --- | --- | --- | --- |
| A, tables only | **10/30 (33%)** | 13/30 (43%) | 4/10 | 5/10 | 4 |
| B, metrics layer | **26/30 (87%)** | 28/30 (93%) | 8/10 | 7/10 | 2 |
| C, ontology | **27/30 (90%)** | 30/30 (100%) | 9/10 | 7/10 | 3 |

| Question | Kind | A | B | C |
| --- | --- | --- | --- | --- |
| q01 top 10 customers by revenue | trap | 0/3 | 3/3 | 3/3 |
| q02 delivery time by region (control) | metric | 3/3 | 3/3 | 2/3 |
| q03 revenue by region | trap | 0/3 | 3/3 | 3/3 |
| q04 top 10 products by revenue | entity | 2/3 | 3/3 | 3/3 |
| q05 late share by region | trap | 0/3 | 3/3 | 3/3 |
| q06 repeat customers | trap | 0/3 | 3/3 | 3/3 |
| q07 same-region orders | entity | 2/3 | 3/3 | 3/3 |
| q08 monthly units of top product | metric | 0/3 | 3/3 | 1/3 |
| q09 delivered orders without payment | entity | 3/3 | 1/3 | 3/3 |
| q10 review score, late vs on time | entity | 0/3 | 1/3 | 3/3 |

**The same traps, the same way.** In condition A, gpt-oss made the small model's mistakes, word for word:
- revenue as `payment_total` (q01, q03);
- late by timestamps (q05: Centro-Oeste 7.94% for 6.50%; q10: 2.57 for 2.27);
- sales of every status (q06: 2,997 for 2,801; q08: 122 units in 2018-01 for 121).

Its other misses in A were careless rather than misled: one `'Delivered'` with a capital letter (q07, answer 0), one no answer, and one top 10 with the wrong filter (q04).

With the layers, the trap questions were right in every run, 24 of 24 across B and C, as they were for the small model. The local model's misses with the layers were of other kinds:
- **q10 in B, 2 misses:** it ignored the metrics layer's definition of late and compared timestamps itself, giving 2.57. The small model's B misses here came from a gap in the layer instead.
- **q09 in B, 2 misses:** one answer of 0 instead of 1, and one conversation with no answer.
- **C, 3 misses:**
  - q08: once it counted every status (122);
  - q08: once it wrote a tool call that was not valid JSON, which Ollama rejected with an error;
  - q02: once it ended with no answer.

**The answer format needed enforcing.** Ollama passes the tool definitions to the model but does not enforce them. In 56 of the 90 conversations, gpt-oss first named the answer's row keys itself (`state`, `canceled_orders`) instead of `label` and `value`. The harness now checks every answer against `submit_answer`'s schema. If it breaks the schema, the model gets an error and can resubmit, at most twice. All 56 were fixed on the first resubmission. The check applies to every model; all 103 answers of the earlier OpenRouter runs pass it, so their results do not change.

**Time.** The local model is free per question, but slower:

| | Local: gpt-oss 20B, laptop | Small: Qwen3.6 27B, OpenRouter |
| --- | --- | --- |
| Median time per conversation (A / B / C) | 42 / 38 / 53 s | 20 / 27 / 26 s |
| Slowest conversation | 729 s | 73 s |
| Tokens written per second | 22 | 67 |
| Model time, 90 conversations | 85 min | 40 min |
| Whole run | about 85 min, one conversation at a time | about 14 min, three at a time |
| Model time per correct answer | 81 s | 34 s |
| Cost | none | 0.95 USD |

Each conversation takes about twice as long. Ollama serves one conversation at a time, so a whole run takes about six times longer. The slowest conversation came straight after the malformed tool call.

gpt-oss also used more turns than the small model: a median of 2 to 4 tool calls against 1 to 2. The API resends the whole conversation on every turn, so its input tokens per conversation were higher: 9,156 / 10,354 / 19,486 for A / B / C, against 4,923 / 6,023 / 10,616.

Only 38% of gpt-oss fits on the 8 GB GPU. A smaller model that fits would write faster, but a model that reasons at length before every call writes more tokens, which can cancel the gain. Speed on a laptop depends on how much the model writes as much as on the GPU.

### What the experiment shows

| Condition | Small: Qwen3.6 27B | Local: gpt-oss 20B |
| --- | --- | --- |
| A, tables only | 43% | 33% |
| B, metrics layer | 93% | 87% |
| C, ontology | 100% | 90% |
| Trap questions: A / B and C | 1 of 12 / 24 of 24 | 0 of 12 / 24 of 24 |

Given only tables, both models answer 4 questions in 10 correctly, and fail in the same predictable ways wherever a business definition is involved. Given the definitions, as a metrics layer or as an ontology, both answer 8 to 10 in 10, and neither falls into a trap. The definitions matter more than the query interface and more than the model: two different open-weights models, one hosted and one on a laptop, gain about the same.

---

## 16. The Databricks bridge

The lab claims its definitions are portable: metrics in YAML, concepts in Turtle, mappings in R2RML, transformations in dbt. Phase 7 tested that claim by building the same lakehouse on **Databricks Free Edition**, a free, serverless workspace. The local lab is unchanged. Databricks is a second target, driven by `just databricks-…` commands from the same tools container, and either one runs without the other.

### What runs where

```mermaid
flowchart LR
  subgraph laptop["Laptop (tools container)"]
    csv["Olist CSVs"]
    dbtl["dbt, MetricFlow<br/>(target databricks)"]
    checks["checks:<br/>local vs Databricks"]
    ontop["Ontop<br/>:8082/sparql"]
  end
  subgraph ws["Databricks Free Edition workspace"]
    vol["Volume<br/>lakehouse.raw.olist"]
    subgraph job["Job lakehouse (bundle)"]
      bronze["bronze task<br/>load_bronze.py, serverless"]
      dbtj["dbt task<br/>dbt build"]
    end
    wh["SQL warehouse<br/>2X-Small, serverless"]
    uc["Unity Catalog: lakehouse<br/>bronze, silver, gold, semantic,<br/>metrics (Iceberg), metric views"]
  end
  csv -- upload --> vol --> bronze --> uc
  bronze -. then .-> dbtj
  dbtj --> wh --> uc
  dbtl -- token --> wh
  checks -- token, and each role --> wh
  ontop -- "service principal<br/>lakehouse-analyst" --> wh
```

- **Data.** `just databricks-upload` creates the `lakehouse` catalog and uploads the nine CSVs to a volume, checking each file's size against the download manifest.
- **The job.** A Databricks Asset Bundle ([databricks/databricks.yml](../databricks/databricks.yml)) defines one job with two tasks:
  - `bronze` runs the same Spark loader as the local lab, on serverless compute;
  - `dbt` runs `dbt build` on the SQL warehouse, creating silver, gold, semantic and the metric views.

  `just databricks-run` deploys and runs the job, which takes about 3.5 minutes.
- **From the laptop.** dbt also runs locally against Databricks (`just dbt-databricks build`), and the metric tables are written from the laptop (`just databricks-metrics`).
- **Tables.** Every table dbt builds is a **managed Iceberg** table in Unity Catalog, the same table format as the local lake. The two small seed tables are Delta, because dbt-databricks refuses Iceberg for seeds.

### What was portable

| Part | Ran unchanged | Changed to run on both | New, Databricks only |
| --- | --- | --- | --- |
| Bronze load | the loader's logic and its row-count check | 2 parameters: input folder and target namespace | upload script, job task |
| dbt models | all silver and gold logic: joins, window functions, `count_if`, decimals | 8 timestamp casts and the calendar table, through 2 small macros; 2 tests rewritten portably; string types in seeds; source catalog from the target | a `databricks` profile target |
| Metrics (MetricFlow) | all 16 metrics and 8 semantic models | 2 entity keys: `varchar` or `string` by target | MetricFlow used as a library to render Databricks SQL |
| Metric tables | the 7 table definitions | the writer can target either platform | |
| Metric views | | | 5 Unity Catalog metric views, generated from the semantic models |
| Ontology | ontology, vocabularies, shapes, R2RML mapping, lenses, SPARQL queries: **no line changed** | | a connection settings file; the Databricks JDBC driver in the Ontop image |
| Access model | the four roles and what each may read | | one service principal per role, Unity Catalog grants |

In numbers: of about 900 lines of dbt models and YAML, 9 lines of SQL and 7 lines of YAML changed, and every change works on both platforms. The ontology needed none. What Databricks needed beyond that is platform glue: the bundle, the upload, the grants, and the scripts that compare both sides.

### What has no direct equivalent

- **Metric views have one source table.** Each semantic model becomes one metric view, joined to its dimensions:
  - `mv_orders`
  - `mv_order_items`
  - `mv_payments`
  - `mv_reviews`
  - `mv_customer_sales`

  15 of the 16 metrics fit. `average_order_value` (GMV divided by delivered orders) combines two semantic models, so it stays in MetricFlow and in the metric tables. It isn't written a second way.
- **Groups.** Free Edition's workspace groups cannot receive Unity Catalog grants, so each role is a service principal of its own. The service principals log in with short-lived OAuth secrets, created when needed, so no role password is stored.
- **Not ported:** Superset, OpenMetadata and the AI experiment harness. Unity Catalog has its own lineage and discovery, and Databricks has its own dashboards. Genie stands in for the experiment, below.
- **Outside engines cannot reach the data on Free Edition.** A test on 2026-12-28 had the lab's own Spark write a table into Unity Catalog through its Iceberg REST endpoint, as a service principal allowed to write to one schema only. Databricks documents this pattern for managed Iceberg tables, written by an engine of your own instead of Databricks compute.

  On Free Edition it fails before any data moves:

  | Step | Result |
  | --- | --- |
  | List tables, read a table's metadata | Allowed, for the principal's own schemas; gold is refused to the writer, as intended |
  | Storage credentials for the data files | None returned, even to the catalog's owner |
  | Ask for credentials directly (temporary table credentials API) | "User does not have EXTERNAL USE SCHEMA on Schema 'lakehouse.gold'" |
  | Create a table through the endpoint | "Not authorized", for the writer and for the owner |
  | Grant `EXTERNAL USE SCHEMA` | "Not applicable… privilege version of the metastore 1.0" |

  Unity Catalog gives storage credentials to an outside engine only if its principal has `EXTERNAL USE SCHEMA`. Free Edition's metastore uses privilege version 1.0, which has no such privilege. Turning on the metastore's external data access setting makes no difference.

  So on Free Edition, Trino, DuckDB or Spark can read the catalog's metadata, but cannot read or write the data. Whether outside engines can write managed tables remains untested here; it needs a paid workspace. The test was removed afterwards: its code, the `landing` schema and the `lakehouse-writer` service principal. The external access setting was turned back off.

### Genie: Databricks' own AI over the metric views

Genie is Databricks' built-in assistant that answers business questions in SQL. The lab creates a Genie space in code (`just databricks-genie`):
- **Data:** the five metric views and nothing else, like the experiment's condition B.
- **Instructions:** one generated text with three parts:
  - from the metrics layer: use the measures;
  - also from the metrics layer: how to compute average order value across two views;
  - from the ontology's vocabulary: region names are Portuguese.

`just databricks-genie-check` asks six reference questions three times each:

| Genie space | Revenue, sales, late deliveries, repeat customers, average order value | Repeat customers in the South | Total |
| --- | --- | --- | --- |
| Metric views only | 15/15 | 1/3 (filtered on "South", but the data says "Sul") | 16/18 |
| Metric views plus the region vocabulary | 15/15 | 3/3 | 18/18 |

It is the experiment's finding again, with a different AI. The metrics layer settles the definitions: revenue, sales and lateness came out right every time. But a business word that differs from the stored value ("South" for `Sul`) needs the vocabulary from the ontology.

#### The experiment's ten questions

The six questions above are all answerable from the metric views. The experiment's ten questions are not: four of them (top customers, top products, sellers and customers in the same region, review scores of late orders) need single customers, products or orders. A second space, "Olist lakehouse (metric views and gold)" (`just databricks-genie --space gold`), adds the nine gold tables to the five metric views. `just databricks-genie-experiment` asks it the ten questions three times each and scores the answers against the experiment's reference SQL.

Three versions of the space were tried. Each changes one thing:

| Question | 1. Instruction: gold only where the metric views cannot answer | 2. That sentence removed | 3. Gold column descriptions added |
| --- | --- | --- | --- |
| q01 top 10 customers by revenue | 2/3 | 0/3 (cities) | 0/3 (cities) |
| q02 average delivery time by region | 3/3 | 3/3 | 3/3 |
| q03 revenue by region | 3/3 | 3/3 | 3/3 |
| q04 top 10 products by revenue | 0/3 (categories) | 0/3 (categories) | 0/3 (categories) |
| q05 late share by region | 3/3 | 3/3 | 3/3 |
| q06 repeat customers | 3/3 | 3/3 | 3/3 |
| q07 seller and customer in the same region | 0/3 | 0/3 (94,681; all delivered orders) | 0/3 (1; 94,681) |
| q08 units of the best-selling product | 0/3 (a category) | 0/3 (a category) | 0/3 (a category, by month) |
| q09 delivered orders with no payment | 3/3 | 3/3 | 3/3 |
| q10 review score, late against on time | 0/3 | 0/3 | 2/3 |
| **Total** | **17/30** | **15/30** | **17/30** |

For comparison, the small model in the experiment scored 13/30 on gold alone, 28/30 with the metrics layer and 30/30 with the ontology as well (section 15).

What the three runs show:
- **The metrics layer worked again.** All five questions the metric views can answer were right in every run, 45 of 45 answers.
- **Genie would not leave the metric views.** For questions about single customers or products it answered by city or by category, from the metric views, though `dim_customer` and `dim_product` were in the space. One answer labelled the category column `product_name`.
- **Wording and descriptions changed little.** Removing the "gold only where needed" sentence did not move Genie to gold. Adding the descriptions of all 86 gold columns (version 3) fixed q10 twice. With three tries per question, the differences between the totals are within chance.
- **q10's failure is the same as the experiment's.** Counting every order with `is_late = false` as on time includes orders never delivered: 4.21 instead of 4.29. Condition B failed on this question the same way.

The likely cause is the space's remaining instruction, "answer with the measures of the metric views". It is right for metric questions and pulls Genie away from gold for all the others. The next things to try would be an instruction that says when to use gold, and example SQL that joins gold tables. Neither was tried. Databricks does not say which model Genie uses, and Free Edition lists Genie without restrictions, so the free tier is unlikely to explain the result.

The scorer is lenient: an answer counts as right if any pairing of its label and value columns matches the reference. Even so, none of the wrong answers came close.

### Does Databricks hold the same lakehouse?

Four checks compare the two platforms directly, and all pass:

| Check | Command | What it compares | Result |
| --- | --- | --- | --- |
| Day one | `just databricks-day-one` | What Free Edition allows: token login, SQL, catalogs, managed Iceberg, metric views, volumes, Git folders | 8/8 |
| Data and metrics | `just databricks-check` | Row counts of all 20 tables; 58 sums and date ranges in gold; the 8 reference values; Iceberg format; the 7 metric tables; the metric views by region against MetricFlow on the laptop | all 74 pass |
| Access | `just databricks-access-check` | Each role reads its schemas, is refused on the others and cannot write | 22/22 |
| Ontology | `just databricks-ontology-check` | The 7 SPARQL reference values and SHACL on one month, through Ontop on Databricks | 9/9 |

GMV is 13,221,498.11, there are 6,534 late deliveries and 2,801 repeat customers, on both platforms and through every path: SQL, MetricFlow, metric views and SPARQL. The same SHACL sample has 258,189 triples on both.

### Lessons

- **"Iceberg" can be reported as Delta.** The Unity Catalog API labels managed Iceberg tables as `DELTA`. `DESCRIBE` and Unity Catalog's own Iceberg REST catalog show they are Iceberg version 2.
- **Timestamps need care.** Trino's `timestamp(6)` has no time zone; on Databricks the match is `timestamp_ntz`, not `timestamp`. The comparison of earliest and latest values proves there is no shift.
- **Adapters do not ignore each other's settings.** dbt-trino turns dbt-databricks' `table_format: iceberg` into a table property Trino rejects, so the setting is applied on Databricks only.
- **Ontop already speaks Databricks.** It maps the Databricks JDBC driver to its Spark SQL dialect, so the mapping ran as written.
- **dbt-databricks does not write column comments on managed Iceberg.** `persist_docs` writes the table comment but skips the columns ("file format parquet does not support that"). Unity Catalog accepts `COMMENT ON COLUMN` on these tables, so a post-hook writes them.
- **Check the privilege model before planning outside engines.** Reading or writing Unity Catalog data from Trino, DuckDB or your own Spark needs `EXTERNAL USE SCHEMA`, which Free Edition's metastore (privilege version 1.0) cannot grant.
- **An AI assistant follows its instructions too well.** Genie, told to answer with the metric views, answered by city or category when asked about customers and products.

What these results mean for a real platform with Databricks in it is discussed in [DATABRICKS-NOTES.md](DATABRICKS-NOTES.md). It covers who should own the Iceberg tables, where the definitions should live, how outside engines and models reach the data, and when to use Genie or an outside model.

---

## 17. Findings worth knowing

Things the lab learned that are not obvious from documentation:

- **Laptop sleep broke every engine's access** (and the fix). Polaris caches vended storage keys and times the cache with the Docker VM's clock, which stops while the laptop sleeps. After 19 hours asleep it served keys that storage had expired. The cache is now capped at 60 seconds. Access control was never weakened: requests failed, nothing extra was allowed.
- **Readers need permission to list views as well as tables.** Trino's Iceberg connector lists views along with tables, and the listing fails without that grant, which Superset hit first.
- **Trino 484 uses the vended keys but not the vended storage endpoint**, so its catalog file still names the endpoint (no keys).
- **SHACL caught an Ontop bug** that every count missed: a dropped `CAST` produced invalid dates while all numbers stayed right.
- **`order` is a reserved word in Trino**, and MetricFlow uses entity names as SQL aliases; the order entity is called `order_id`.
- **Region names differ by layer**: Portuguese in gold, English and Portuguese in the ontology. The experiment's scorer treats both as the same label.
- **Ontop's R2RML export was not stable** (random names and order); the lab now writes it in a canonical form.

---

## 18. Running the lab

Requirements: Docker Desktop, [`just`](https://just.systems), about 8 GB of free memory for the full stack, and a free Kaggle account. No Python is needed on the host.

| Step | Command |
| --- | --- |
| Create `.env` with random passwords | `just init` |
| Start the core stack | `just up` |
| Download, load, build, reconcile | `just pipeline` |
| Metrics layer, metric tables, Ossie export | `just semantic` |
| Start Superset, create its dashboard | `just up-semantic`, `just superset` |
| Start OpenMetadata, fill it | `just up-gov`, `just catalog` |
| Start Ontop, build the ontology files | `just up-ontology` |
| Run the checks | `just access-check`, `just metrics-check`, `just ontology-check` |
| SQL shell as a given user | `just trino analyst` |
| Experiment | `just experiment-gold`, `just experiment strong`, `just experiment-report` |
| Experiment with the local model (Ollama on the host) | `just experiment-ollama`, `just experiment local` |
| Refresh this report's screenshots | `just report-screenshots` |
| Databricks: catalog, data, grants | `just databricks-upload`, `just databricks-grants` (needs `DATABRICKS_HOST` and `DATABRICKS_TOKEN` in `.env`) |
| Databricks: job (bronze, dbt, metric views) | `just databricks-run` |
| Databricks: metric tables, Ontop | `just databricks-metrics`, `just databricks-ontop` |
| Databricks: checks | `just databricks-check`, `just databricks-access-check`, `just databricks-ontology-check` |
| Databricks: Genie space, and its questions | `just databricks-genie`, `just databricks-genie-check --repeats 3` |
| Databricks: Genie with gold, the ten experiment questions | `just databricks-genie --space gold`, `just databricks-genie-experiment` |
| Stop (keep data) / delete everything | `just down` / `just nuke` |

Logins: Superset `admin`, OpenMetadata `admin@open-metadata.org`, passwords in `.env`.

---

## 19. What comes next

1. **Phase 6, the experiment:** done for the small hosted model and a local model (section 15). The strong model is not run, to save cost.
2. **Phase 7, Databricks bridge:** done (section 16), including two Genie spaces: one over the metric views, one over the metric views and gold.
3. **Phase 8, Kubernetes:** deferred. The plan is to move the stack to k3d with Helm charts where they exist; phases 2 to 6 must still pass.

---

## 20. Appendix: versions and repository layout

### Repository

```
compose/            Docker Compose stack, one folder per service; versions.env pins everything
ingest/             Kaggle download and Spark load to bronze
dbt/                dbt project: silver, gold, semantic models and metrics, seeds, tests, metric views
databricks/         Databricks Asset Bundle: the job (bronze, dbt)
semantic/           Ossie export of the metrics layer (generated, committed)
ontology/           OWL, SKOS, SHACL, mappings, SPARQL queries, summary for the AI
experiment/         Questions, models, generated contexts, results report
scripts/            Checks, OpenMetadata and Superset setup, ontology build, experiment harness, report, Databricks
docs/               PLAN.md, IMPLEMENTATION.md, DATABRICKS-NOTES.md, this report and its screenshots
justfile            Every command
```

### Pinned versions

SeaweedFS 4.59 · Postgres 17.12 · Polaris 1.9.1 · Trino 484 · Spark 4.1.4 with Iceberg 1.12.0 · DuckDB 2.0.1 · dbt-core 1.12.8 with dbt-trino 1.12.0 · dbt-metricflow 0.16.0 · Superset 6.1.0 · Ontop 5.5.0 · pySHACL 0.40.2 · rdflib 7.6.0 · OpenMetadata 2.1.2 · Elasticsearch 9.3.0 · openai (Python) 3.76.1 · Playwright 1.66.1. Databricks: dbt-databricks 1.13.2 · databricks-sql-connector 4.9.0 · databricks-sdk 0.157.0 · Databricks CLI 1.33.0 · Databricks JDBC 3.5.0.
