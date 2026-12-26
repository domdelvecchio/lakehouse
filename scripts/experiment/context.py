"""Writes experiment/contexts/{A,B,C}.md: what the model is told in each condition.

  A (raw)       the task, plus the gold tables' column names and types (no descriptions),
                as the `ai` user sees them in Trino.
  B (metrics)   A, plus the metrics layer: each metric's name, label, type and definition,
                and the dimensions it can be grouped by (from dbt's semantic manifest).
  C (ontology)  A, plus ontology/summary.md (classes, properties, definitions, vocabularies,
                metrics and example queries).

The files are committed and covered by the layers' Git tag, so a run can be traced to
exactly what the model saw.

Run: just experiment-context
"""
import json
from collections import defaultdict
from pathlib import Path

from lab import trino_cursor

OUT = Path("/work/experiment/contexts")
MANIFEST = Path("/work/dbt/target/semantic_manifest.json")
SUMMARY = Path("/work/ontology/summary.md")

TASK = """You are a data analyst answering one business question about Olist, a Brazilian
e-commerce marketplace. Amounts are in Brazilian reais (BRL).

Use the tools to query the data, then call submit_answer exactly once with the final answer:
a single number in `value`, or a list of labelled numbers in `rows` (for example one per region).
Give numbers unrounded where possible. Do not ask questions back; if the question is ambiguous,
choose the most reasonable business interpretation and say which in the explanation.
"""


def raw_schema() -> str:
    cur = trino_cursor("ai")
    cur.execute("""select table_name, column_name, data_type from information_schema.columns
                   where table_schema = 'gold' order by table_name, ordinal_position""")
    tables = defaultdict(list)
    for table, column, dtype in cur.fetchall():
        tables[table].append(f"{column} {dtype}")
    lines = ["## Data", "", "Trino SQL (catalog `lake_ai`, schema `gold`), tool `run_sql`. Tables:", ""]
    lines += [f"- `gold.{t}`: {', '.join(cols)}" for t, cols in sorted(tables.items())]
    return "\n".join(lines)


def metrics_layer() -> str:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    lines = ["## Metrics layer", "",
             "Governed metric definitions, queried with the tool `query_metric` (MetricFlow). "
             "Prefer a metric over hand-written SQL when one fits the question.", "", "### Metrics", ""]
    for m in sorted(manifest["metrics"], key=lambda m: m["name"]):
        desc = " ".join((m.get("description") or "").split())
        lines.append(f"- `{m['name']}` ({m.get('label') or m['name']}, {m['type']}): {desc}")
    lines += ["", "### Dimensions", "",
              "Group by `metric_time` at a grain (`metric_time__day`, `__week`, `__month`, `__quarter`, "
              "`__year`): for each metric, the date it is attributed to (the purchase date for sales). "
              "Other dimensions are named `<entity>__<dimension>`:", ""]
    for sm in sorted(manifest["semantic_models"], key=lambda s: s["name"]):
        primary = next((e["name"] for e in sm["entities"] if e["type"] in ("primary", "unique")),
                       sm.get("primary_entity"))
        entity = sm.get("primary_entity") or primary
        dims = []
        for d in sm.get("dimensions", []):
            text = f"`{entity}__{d['name']}`"
            if d.get("description"):
                text += f" ({' '.join(d['description'].split())})"
            dims.append(text)
        if dims:
            lines.append(f"- {sm['name']}: {', '.join(dims)}")
    lines += ["", "Example: metrics `gmv`, group_by `customer__region_name`, "
              "where `{{ TimeDimension('metric_time', 'day') }} >= '2018-01-01'`."]
    return "\n".join(lines)


# The summary's own example queries are the exit-check queries of phase 5, close to answers to
# the trap questions; condition B gets no worked answers either, so C gets a neutral example.
SPARQL_EXAMPLE = """## Example query

Orders by status:

```sparql
PREFIX : <https://lakehouse.lab/olist/ontology#>
SELECT ?status (COUNT(?order) AS ?orders) WHERE { ?order a :Order ; :orderStatus ?status . }
GROUP BY ?status ORDER BY DESC(?orders)
```"""


def ontology() -> str:
    body = SUMMARY.read_text(encoding="utf-8").split("\n", 1)[1]   # drop the summary's own title
    body = body.split("## Example queries", 1)[0].rstrip()
    # The generator line is for maintainers, not the model.
    body = "\n".join(l for l in body.splitlines() if not l.startswith("Generated from "))
    # rdflib names the geography prefix geo1 in the summary; say the prefixes the model can use.
    body = body.replace("geo1:", "geo:").replace(
        "`xsd: <http://www.w3.org/2001/XMLSchema#>`.",
        "`xsd: <http://www.w3.org/2001/XMLSchema#>`, `cat: <https://lakehouse.lab/olist/vocab/category/>`, "
        "`geo: <https://lakehouse.lab/olist/vocab/geo/>`.")
    return ("## Ontology\n\nThe business concepts, definitions and relationships, queried with SPARQL "
            "through the tool `run_sparql` (a virtual knowledge graph over the same data). Prefer the "
            "ontology's classes and definitions when they fit the question.\n" + body + "\n\n" + SPARQL_EXAMPLE)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    base = TASK + "\n" + raw_schema()
    contexts = {"A": base, "B": base + "\n\n" + metrics_layer(), "C": base + "\n\n" + ontology()}
    for name, text in contexts.items():
        path = OUT / f"{name}.md"
        path.write_text(text + "\n", encoding="utf-8")
        print(f"ok   contexts/{name}.md ({len(text):,} characters)")


if __name__ == "__main__":
    main()
