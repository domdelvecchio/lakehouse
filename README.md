# Local lakehouse lab: catalog, semantic layer and ontology

A small but complete data lakehouse that runs on one laptop with Docker, built to answer one question with evidence:

> **Does giving an AI model a metrics layer or an ontology make it answer business questions more accurately than giving it tables alone?**

It holds about 100,000 real orders from [Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce), a Brazilian marketplace. On top of them it has:
- Iceberg tables in S3-compatible storage, behind a governed REST catalog;
- medallion layers built with dbt;
- 16 governed metrics (MetricFlow, exported to Apache Ossie);
- a W3C ontology (OWL, SKOS, SHACL) served as a virtual knowledge graph;
- a data catalog with lineage, and dashboards;
- an AI experiment harness.

## Result

The same 10 business questions were asked to a small open-weights model (Qwen3.6 27B), 3 times each, in three conditions:

| Condition | The model gets | Correct | Cost per correct answer |
| --- | --- | ---: | ---: |
| A | Table and column names only | 43% | $0.020 |
| B | A + the metrics layer | 93% | $0.011 |
| C | A + the ontology | 100% | $0.013 |

With tables only, the model fell into the dataset's semantic traps every time:
- it took payments as revenue;
- it compared timestamps where "late" means comparing dates;
- it counted undelivered orders as sales.

With the definitions in its context, it avoided all of them. Most of the gain came from reading the definitions, not from the extra query tool. Details are in [docs/REPORT.md](docs/REPORT.md#15-the-ai-experiment).

## Architecture

```mermaid
flowchart LR
  CSV[Olist CSVs] --> SP[Spark]
  SP --> P{{Apache Polaris<br/>Iceberg REST catalog}}
  T[Trino] --> P
  D[DuckDB] --> P
  P --> S3[(SeaweedFS<br/>S3 storage)]
  DBT[dbt: silver, gold] --> T
  MF[MetricFlow: 16 metrics] --> T
  ON[Ontop: SPARQL] --> T
  SS[Superset] --> T
  AI[AI harness] --> T & MF & ON
  OM[OpenMetadata] -.-> T
```

- **Storage, table format, catalog and compute are separate,** joined only by open standards. Every engine finds tables through Polaris and gets short-lived storage credentials, scoped to one table, from it.
- **Business definitions live in versioned code:** metrics in YAML, concepts in Turtle, mappings in R2RML.
- **Every phase ends with an automated check:** access control, data reconciliation, metric reference values, SPARQL results and SHACL validation, about 190 checks in all.

| Layer | Component |
| --- | --- |
| Storage | SeaweedFS (S3 API, STS) |
| Table format and catalog | Apache Iceberg, Apache Polaris |
| Compute | Apache Spark, Trino, DuckDB |
| Transform | dbt-trino |
| Metrics | MetricFlow, Apache Ossie export |
| Ontology | OWL 2 QL, SKOS, SHACL, R2RML, Ontop |
| Discovery | OpenMetadata |
| BI | Apache Superset |

All versions are pinned in [compose/versions.env](compose/versions.env).

## Running it

You need:
- Docker Desktop, with about 8 GB of free memory for the full stack;
- [`just`](https://just.systems);
- a free Kaggle account, for the dataset.

No Python is needed on the host. Recipes are written for PowerShell (Windows).

```
just init            # create .env with random passwords; add KAGGLE_API_TOKEN to it
just up              # storage, catalog, Spark, Trino, tools
just pipeline        # download, load bronze, dbt build, reconcile
just semantic        # metrics layer, metric tables, Ossie export
just up-ontology     # Ontop SPARQL endpoint and ontology files
just access-check    # and metrics-check, ontology-check
```

Optional:
- `just up-semantic` and `just superset` start Superset and build its dashboard: http://localhost:8088.
- `just up-gov` and `just catalog` start OpenMetadata and fill it: http://localhost:8585.
- The AI experiment needs an OpenRouter key in `.env`: see [docs/REPORT.md](docs/REPORT.md#17-running-the-lab).

Run `just` to list every recipe.

## Documentation

- [docs/REPORT.md](docs/REPORT.md): the whole lab for a reader who reads nothing else. It covers the data model, layers, access control, metrics, ontology, checks and the experiment, with diagrams and screenshots.
- [docs/PLAN.md](docs/PLAN.md): the original plan and its phases.
- [docs/IMPLEMENTATION.md](docs/IMPLEMENTATION.md): decisions, findings and exit checks, phase by phase.

## Status

| Phase | State |
| --- | --- |
| 1–5: foundations, medallion layers, governance, metrics layer, ontology | Done |
| 6: AI experiment | Done for the small model |
| 7: Databricks Free Edition bridge | In progress |
| 8: Kubernetes (k3d) | Planned |

This is a learning lab. It is not hardened for production: for example, it uses a self-signed certificate for Trino and default token keys for OpenMetadata.

## Data and licence

The code is licensed under the [Apache License 2.0](LICENSE).

The Olist dataset is **not** included. `just download` fetches it from Kaggle, where it is published by Olist under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). Its use here is non-commercial and attributed.
