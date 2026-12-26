"""The tools the model can call, as OpenAI-style function definitions, and their implementations.

  run_sql       Trino as the read-only user `ai` (catalog lake_ai: gold only). All conditions.
  query_metric  MetricFlow: compiled with `mf query --explain`, run as the read-only analyst.
                Condition B.
  run_sparql    Ontop's SPARQL endpoint (Trino as `ontop`). Condition C.
  submit_answer The final answer; ends the conversation.

Results go back to the model as text: at most MAX_ROWS rows, plus the total row count.
Errors go back too, so the model can correct itself.
"""
import json
import re
import subprocess

import requests

from lab import trino_cursor

MAX_ROWS = 50
ONTOP = "http://ontop:8080/sparql"


def _table(columns: list[str], rows: list) -> str:
    shown = rows[:MAX_ROWS]
    lines = ["\t".join(columns)] + ["\t".join("" if v is None else str(v) for v in r) for r in shown]
    more = f"\n... {len(rows) - MAX_ROWS} more rows not shown" if len(rows) > MAX_ROWS else ""
    return f"{len(rows)} rows\n" + "\n".join(lines) + more


def run_sql(sql: str) -> str:
    cur = trino_cursor("ai")
    cur.execute(sql)
    rows = cur.fetchall()
    return _table([d[0] for d in cur.description or []], rows)


# Names the model passes to MetricFlow: metric and dimension names, and grains.
_NAME = re.compile(r"^[a-z][a-z0-9_]*(__[a-z0-9_]+)*$")
_ORDER = re.compile(r"^-?[a-z][a-z0-9_]*(__[a-z0-9_]+)*$")


def query_metric(metrics: list[str], group_by: list[str] | None = None, where: str | None = None,
                 order_by: list[str] | None = None, limit: int | None = None) -> str:
    group_by, order_by = group_by or [], order_by or []
    bad = [n for n in metrics + group_by if not _NAME.match(n)] + [o for o in order_by if not _ORDER.match(o)]
    if bad or not metrics:
        return f"Error: invalid metric or dimension names: {bad or 'no metrics given'}"
    args = ["mf", "query", "--explain", "--metrics", ",".join(metrics)]
    if group_by:
        args += ["--group-by", ",".join(group_by)]
    if where:
        args += ["--where", where]
    if order_by:
        args += ["--order", ",".join(order_by)]
    if limit:
        args += ["--limit", str(int(limit))]
    run = subprocess.run(args, cwd="/work/dbt", capture_output=True, text=True, timeout=180)
    if run.returncode != 0 or "🔎 SQL" not in run.stdout:
        text = re.sub(r"\x1b\[[0-9;]*m", "", run.stdout + run.stderr)
        lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith(("⠋", "⠙", "⠹", "⠸",
                 "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")) and "keyring" not in l]
        return "Error from MetricFlow:\n" + "\n".join(lines[-25:])
    sql = run.stdout.split("🔎 SQL", 1)[1].split("\n", 1)[1].strip()
    # MetricFlow compiles against the engineer's catalog; run it read-only as the analyst instead.
    sql = sql.replace('"lake_engineer".', '"lake_analyst".')
    cur = trino_cursor("analyst")
    cur.execute(sql)
    rows = cur.fetchall()
    return _table([d[0] for d in cur.description or []], rows)


def run_sparql(query: str) -> str:
    r = requests.post(ONTOP, data={"query": query}, timeout=300,
                      headers={"Accept": "application/sparql-results+json"})
    if not r.ok:
        return f"Error {r.status_code} from the SPARQL endpoint:\n{r.text[:2000]}"
    data = r.json()
    columns = data["head"]["vars"]
    rows = [[b.get(c, {}).get("value") for c in columns] for b in data["results"]["bindings"]]
    return _table(columns, rows)


ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "value": {"type": ["number", "null"],
                  "description": "The answer, when it is a single number. Null if the answer is a list."},
        "rows": {"type": "array", "description": "The answer, when it is a list of labelled numbers "
                 "(e.g. one value per region or per month). Empty if the answer is a single number.",
                 "items": {"type": "object", "properties": {"label": {"type": "string"}, "value": {"type": "number"}},
                           "required": ["label", "value"]}},
        "explanation": {"type": "string", "description": "One or two sentences: how the answer was "
                        "computed, including the definition used."},
    },
    "required": ["value", "rows", "explanation"],
}


def _fn(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": required}}}


RUN_SQL = _fn("run_sql", "Run one read-only SQL query on Trino (catalog lake_ai, schema gold) and get "
              f"the result (at most {MAX_ROWS} rows are shown).",
              {"sql": {"type": "string", "description": "A single Trino SQL query."}}, ["sql"])
QUERY_METRIC = _fn(
    "query_metric", "Query metrics from the metrics layer (MetricFlow). Returns the metric values, "
    f"grouped by the given dimensions (at most {MAX_ROWS} rows are shown).",
    {"metrics": {"type": "array", "items": {"type": "string"}, "description": "Metric names."},
     "group_by": {"type": "array", "items": {"type": "string"},
                  "description": "Dimension names, e.g. customer__region_name, or metric_time with a grain, "
                                 "e.g. metric_time__month or metric_time__year."},
     "where": {"type": "string", "description": "Optional filter in MetricFlow syntax, e.g. "
               "{{ Dimension('customer__region_name') }} = 'Sul' or "
               "{{ TimeDimension('metric_time', 'day') }} >= '2017-01-01'."},
     "order_by": {"type": "array", "items": {"type": "string"},
                  "description": "Optional: metric or dimension names; prefix with - for descending."},
     "limit": {"type": "integer", "description": "Optional maximum number of rows."}},
    ["metrics"])
RUN_SPARQL = _fn("run_sparql", "Run one SPARQL query on the ontology's endpoint (a virtual knowledge graph "
                 f"over the same data) and get the result (at most {MAX_ROWS} rows are shown).",
                 {"query": {"type": "string", "description": "A SPARQL 1.1 SELECT query."}}, ["query"])
SUBMIT = {"type": "function", "function": {
    "name": "submit_answer", "description": "Submit the final answer. Call it exactly once, at the end.",
    "parameters": ANSWER_SCHEMA}}

TOOLS = {"A": [RUN_SQL, SUBMIT], "B": [RUN_SQL, QUERY_METRIC, SUBMIT], "C": [RUN_SQL, RUN_SPARQL, SUBMIT]}
IMPL = {"run_sql": lambda a: run_sql(a["sql"]),
        "query_metric": lambda a: query_metric(a["metrics"], a.get("group_by"), a.get("where"),
                                               a.get("order_by"), a.get("limit")),
        "run_sparql": lambda a: run_sparql(a["query"])}


def call(name: str, arguments: str, condition: str) -> str:
    """Run a tool the model asked for. Every failure is returned as text, never raised."""
    allowed = {t["function"]["name"] for t in TOOLS[condition]}
    if name not in allowed or name == "submit_answer":
        return f"Error: unknown tool {name!r}"
    try:
        return IMPL[name](json.loads(arguments or "{}"))
    except Exception as exc:  # noqa: BLE001 - the model sees the error and can retry
        msg = str(exc)
        info = getattr(exc, "message", None)
        return f"Error: {info or msg}"[:3000]
