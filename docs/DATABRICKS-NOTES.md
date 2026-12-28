# Notes on Databricks: tables, definitions and AI

**Written:** 2026-12-28, from what this lab built and measured, and from Databricks' documentation at that date. Several of the features below are recent or in preview; check the current documentation before relying on them.

These notes answer four questions that come up when the lab's design is applied to a real platform with Databricks in it:

1. Should the Iceberg tables be managed by Databricks, or stay outside it?
2. Should the metrics and the ontology live in Unity Catalog?
3. Can outside engines and AI models use that information and query the data, with Trino or DuckDB?
4. When is Genie the right AI, and when an outside model?

## In short

- **Tables:** keep Iceberg as the format, and let one catalog own the commits of each table. If Databricks is the main platform, that is Unity Catalog. Its managed Iceberg tables can also be written by engines of your own, through its Iceberg REST endpoint, so you can keep heavy ingestion off Databricks compute. Tables that another platform owns come in as read-only foreign tables.
- **Definitions:** keep the metrics and the ontology in Git, and generate what each platform needs from them: Unity Catalog metric views, comments and Genie instructions, metric tables for other tools, and the context for outside AI. Unity Catalog is a place to publish definitions, not to author them.
- **Outside access:** engines and models outside Databricks can read the catalog and the data. There are two catches:
  - tables with row filters or column masks need an extra Databricks service;
  - the metastore must support `EXTERNAL USE SCHEMA`. Free Edition's does not.
- **AI:** whatever reads the data must also be given the definitions. Then:
  - Genie suits business users asking metric questions over metric views;
  - outside models suit applications, questions about single records, cross-platform data, and anything that must be measured and repeated.
  
  The two can be combined: an outside agent can call Genie as a tool.

## What the lab showed

| Finding | Evidence |
| --- | --- |
| The same lakehouse ports to Databricks with few changes | 9 lines of dbt SQL changed; all 74 comparisons of data and metrics equal (`just databricks-check`); the ontology ran unchanged through Ontop over Databricks (9/9) |
| Definitions decide AI accuracy | Tables only: 43% (hosted Qwen3.6 27B) and 33% (gpt-oss 20B on a laptop) |
| | With the metrics layer: 93% and 87% |
| | With the ontology: 100% and 90% |
| | The four trap questions: 1 of 12 and 0 of 12 right on tables only, 24 of 24 with either layer, for both models (REPORT.md section 15) |
| Definitions matter more than the query interface | With the ontology, the model used SPARQL in only 10 of 30 conversations and was right in all 30; most of the gain came from the definitions in its context |
| Genie is good at what metric views answer | 18/18 on metric questions over the five metric views with the ontology's region vocabulary, 16/18 without it |
| Genie is weak on questions about single records | 17/30 on the experiment's ten questions with the gold tables added: it answered "top customers" by city and "top products" by category, from the metric views |
| Free Edition blocks outside engines from the data | Metadata is readable through the Iceberg REST endpoint, but no storage credentials are vended and no table can be created: `EXTERNAL USE SCHEMA` does not exist on its metastore (privilege version 1.0) |

## 1. Who owns the tables

An Iceberg table has one catalog that records its commits. Unity Catalog can hold three kinds:

| Kind | Who writes | Who governs | What Databricks can do |
| --- | --- | --- | --- |
| Managed Iceberg, written by Databricks | Databricks jobs and SQL warehouses | Unity Catalog | Everything, including automatic optimization and maintenance |
| Managed Iceberg, written from outside | Your own engines (Spark, Flink, Trino, PyIceberg) through Unity Catalog's Iceberg REST endpoint | Unity Catalog, for reads and writes alike | Everything. Commits go through Unity Catalog; the compute is yours |
| Foreign Iceberg (Glue, Hive, Snowflake and others, federated into Unity Catalog) | Whatever writes to the other catalog | The other catalog for writes; Unity Catalog for reads inside Databricks | Read only; no optimization or maintenance |

**Which to choose:**

| If | Then |
| --- | --- |
| Databricks is the main platform | Managed Iceberg in Unity Catalog. Other engines still read and write it through the Iceberg REST endpoint, so the lock-in is small: the format is open, and so is the protocol. |
| Several platforms write, or Databricks is one consumer among others | An external catalog (Polaris, Glue) owns the tables, and Databricks reads them as foreign tables. You keep independence, but governance is split across two catalogs. |
| Processes write directly (applications, ingestion services, streams) | Managed tables written from outside, each process as its own service principal with `MODIFY` on its own tables only |
| Ingestion or transformation would cost too much on Databricks | Run it on your own compute, writing managed tables from outside. The lab's dbt project ran unchanged on Trino and on Databricks, so silver and gold can be built on either side. |

A typical mix: raw and bronze written by your own compute, where volumes and streaming make Databricks compute expensive; silver and gold built by dbt wherever it is cheapest; metric views and Genie on Databricks, as they exist only there.

**Rules for the mix:**
- **One owner per table.** Never register the same table in two catalogs and write through both. Each catalog keeps its own pointer to the current metadata, so the other one silently falls behind, or the histories diverge.
- **Maintenance stays with the owner.** Unity Catalog maintains its managed tables, billed as serverless compute, even when the writes come from outside. Foreign tables are compacted and expired by the platform that owns them.
- **Costs move rather than disappear.** Databricks compute is saved; your own clusters, their operation and on-call, and any cross-region network traffic are added.
- **Foreign tables have limits.** Per third-party sources: no partition evolution, the main branch only, and time travel only to snapshots Databricks has already read.

## 2. Where the definitions live

**Metrics.** Define them once in Git, as the lab does with dbt semantic models and MetricFlow, and generate the rest:

| Target | For |
| --- | --- |
| Unity Catalog metric views | Genie, Databricks dashboards, SQL on Databricks |
| Metric tables | BI tools and engines that cannot evaluate metric views |
| The Ossie export (Open Semantic Interchange) | Other semantic layers |
| The context of outside models | AI outside Databricks |

The lab does exactly this. `databricks-check` compares the metric views with MetricFlow, region by region, and they agree.

Metric views are Databricks objects. Outside tools can query them only through a Databricks SQL warehouse (SQL, JDBC/ODBC or a managed MCP server). Trino and DuckDB cannot evaluate them, as they are not Iceberg tables.

A metric view also has one source table. One of the lab's 16 metrics, average order value, combines two semantic models and has no metric view. It stays in MetricFlow and the metric tables, and Genie is told how to compute it.

**Ontology.** Unity Catalog has no place for OWL, SKOS or SHACL. Keep the files in Git and publish what does the work:
- descriptions, as table and column comments;
- the controlled vocabularies, as lookup tables, and in the Genie instructions;
- SPARQL, where needed, through Ontop over a Databricks SQL warehouse, as phase 7 did.

The experiment says where the value is: in the definitions the model reads, not in the query language. Genie went from 16/18 to 18/18 only when the instructions gave it the region vocabulary ("South" is `Sul` in the data).

**dbt-databricks 1.13.2 note:** `persist_docs` writes table comments on managed Iceberg tables but skips column comments. The lab writes them with a post-hook.

## 3. How outside engines and models reach the data

| Route | How | Cost and governance |
| --- | --- | --- |
| Straight to the data | Trino's Iceberg connector, DuckDB or Spark, through the Iceberg REST endpoint with credentials vended per principal. The definitions come from Unity Catalog's APIs or from Git, into the model's context. | No warehouse cost. Table-level grants apply; see the restrictions below |
| Through Databricks | The SQL Statement API, JDBC/ODBC, or Databricks' managed MCP servers (SQL, Genie) | Every policy applies, including masks; metric views work. A SQL warehouse is billed |

**Restrictions on the direct route:**
- **Row filters and column masks.** Unity Catalog does not vend credentials for tables that have them. Databricks' cross-engine ABAC can serve them anyway: the external engine's read goes through a Databricks serverless layer that applies the policies. That layer is billed, and it is slower for large scans.
- **The privilege model.** Vending needs `EXTERNAL USE SCHEMA` on the schema, and the metastore must have that privilege.

  The lab's test on Free Edition failed here:
  - the metastore is on privilege version 1.0, where the privilege does not exist;
  - no credentials were vended, even to the owner;
  - no table could be created through the endpoint.

  In a real workspace, check the metastore's privilege version first.

**For both routes:** reaching the data is not enough. With tables only, both models fell into every definitional trap; with the definitions, neither did.

## 4. Genie or outside models

| Use Genie when | Use outside models when |
| --- | --- |
| Business users ask in Databricks, with their own Unity Catalog identity | The AI runs in your own application or agent |
| The questions are metrics over time and dimensions, which the metric views answer | The questions are about single records and relationships (top customers, review scores of late orders), or need joins the metric views do not have |
| Nothing should be built or run | The model matters: a stronger one, an on-premises one, or one that keeps data in your network |
| You can accept a model you cannot choose or see, and limited instructions (one text instruction) | You need data outside Databricks, extra tools (MetricFlow, SPARQL), or accuracy you can measure and repeat |

What the lab saw of Genie:
- Genie keeps to its instructions. Told to answer with the metric views, it answered "top 10 customers" by city, though the customer table was in the space.
- Column descriptions in Unity Catalog did not change that.
- The next things to try would be instructions that say when to use the tables, and example SQL that joins them.

**The middle way:** an outside agent can call Genie as one of its tools, through Databricks' managed MCP server for a Genie space (in preview). It sends the metric questions to Genie, and answers the rest itself, with SQL and the definitions in its context. Note that the MCP tool does not pass conversation history to Genie.

**Local models** are an option for the outside route. In the lab, gpt-oss 20B ran on a laptop's 8 GB GPU, with no cost per question:
- it reached 87% with the metrics layer and 90% with the ontology;
- each conversation took about twice as long as with the hosted model;
- a full run took about six times as long, as it ran one conversation at a time.

## A shape that fits most cases

```mermaid
flowchart LR
  subgraph git[Git: the definitions]
    sem[dbt semantic models<br/>MetricFlow]
    ont[Ontology<br/>OWL, SKOS, SHACL]
  end
  subgraph compute[Your own compute]
    ing[Ingestion<br/>Spark, Flink]
    trino[Trino, DuckDB]
  end
  subgraph dbx[Databricks]
    uc[(Unity Catalog<br/>managed Iceberg)]
    mv[Metric views]
    genie[Genie]
  end
  agent[Outside agent<br/>hosted or local model]
  ing -- writes, Iceberg REST --> uc
  trino -- reads, Iceberg REST --> uc
  sem -- generates --> mv
  ont -- comments, vocabulary, instructions --> uc
  ont -- instructions --> genie
  mv --> genie
  sem -- context --> agent
  ont -- context --> agent
  agent -- SQL --> trino
  agent -- metric questions, MCP --> genie
```

## Questions to settle first

1. Is Databricks the main platform, or one of several? That decides who owns the tables.
2. Do other platforms or processes write the same tables? Then each table needs one owning catalog, and service principals with narrow write grants.
3. Do outside engines need row- or column-level security? Then budget for cross-engine ABAC, or keep those reads on Databricks.
4. Does the metastore support `EXTERNAL USE SCHEMA`? Without it there is no outside access to data at all.
5. May data go to a hosted model? If not, the outside route needs a local or private model.
6. Who asks the questions? Business users in Databricks suggest Genie; applications and analysts with harder questions suggest an outside agent, with the definitions in its context.

## Not tested in the lab

- Writing managed Iceberg tables from outside: blocked on Free Edition; it needs a paid workspace.
- Cross-engine ABAC for tables with row filters or column masks.
- dbt-trino building silver and gold directly in Unity Catalog's managed tables.
- Genie as a tool of an outside agent, through the managed MCP server.

## Sources

- [Databricks: Unity Catalog managed tables for Delta Lake and Apache Iceberg](https://docs.databricks.com/gcp/en/tables/managed)
- [Databricks: Apache Iceberg on Databricks and Unity Catalog](https://www.databricks.com/iceberg/about)
- [Databricks: foreign tables](https://docs.databricks.com/aws/en/tables/foreign)
- [Databricks: catalog federation](https://docs.databricks.com/aws/en/query-federation/catalog-federation)
- [Databricks: credential vending for external system access](https://docs.databricks.com/gcp/en/external-access/credential-vending)
- [Databricks: control external access to data in Unity Catalog](https://docs.databricks.com/data-governance/unity-catalog/access-open-api.html)
- [Databricks: cross-engine attribute-based access controls](https://docs.databricks.com/aws/en/external-access/cross-engine-abac)
- [Databricks: managed MCP servers](https://docs.databricks.com/aws/en/agents/mcp/managed-mcp)
- [Databricks: Genie agent MCP server](https://docs.databricks.com/aws/en/agents/mcp-tools/genie-agent)
- [Databricks blog: Iceberg v3 GA, open sharing and unified governance](https://www.databricks.com/blog/unity-catalog-and-next-era-apache-icebergtm)
- [Databricks blog: Unity Catalog business semantics](https://www.databricks.com/blog/redefining-semantics-data-layer-future-bi-and-ai)
- [Atlan: Polaris vs Unity Catalog vs Glue vs Open Catalog](https://atlan.com/know/iceberg/polaris-vs-unity-catalog-vs-glue-vs-snowflake-open-catalog/)
- [Atlan: the Unity Catalog semantic layer](https://atlan.com/know/ai-agent/semantic-layer/unity-catalog-semantic-layer/)
- [Microsoft community: cross-engine ABAC on Azure Databricks](https://techcommunity.microsoft.com/t5/azure/cross-engine-abac-on-azure-databricks-governing-external-spark/m-p/4565409)
- [Datus: Apache Ossie and warehouse-native semantics](https://datus.ai/blog/osi-vs-warehouse-native-semantics/)

The lab's own results: [REPORT.md](REPORT.md) sections 15 (the AI experiment) and 16 (the Databricks bridge).
