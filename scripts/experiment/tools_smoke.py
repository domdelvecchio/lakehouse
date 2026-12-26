"""Calls each experiment tool directly, as the harness would, to check the wiring (`just experiment-smoke`).

Each tool returns text; errors come back as text too, so a refusal is a pass where one is expected.
"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, "/work/scripts/experiment")
from tools import call  # noqa: E402

CASES = [
    # (label, tool, arguments, condition, text the result must contain)
    ("run_sql reads gold", "run_sql",
     {"sql": "select count(*) as n from gold.fct_orders"}, "A", "99441"),
    ("run_sql refused on semantic", "run_sql",
     {"sql": "select count(*) from semantic.customer_delivered_orders"}, "A", "rror"),
    ("run_sql refused on another catalog", "run_sql",
     {"sql": "select count(*) from lake_analyst.metrics.sales_monthly"}, "A", "rror"),
    ("run_sql refuses writes", "run_sql",
     {"sql": "create table gold.x as select 1 as a"}, "A", "rror"),
    ("query_metric gmv", "query_metric",
     {"metrics": ["gmv"]}, "B", "13221498.11"),
    ("query_metric late deliveries by region", "query_metric",
     {"metrics": ["late_deliveries"], "group_by": ["customer__region_name"]}, "B", "Sul"),
    ("query_metric rejects unknown metric", "query_metric",
     {"metrics": ["revenue; drop table x"]}, "B", "rror"),
    ("query_metric not offered in A", "query_metric",
     {"metrics": ["gmv"]}, "A", "rror"),
    ("run_sparql sales", "run_sparql",
     {"query": "PREFIX : <https://lakehouse.lab/olist/ontology#> "
               "SELECT (COUNT(?s) AS ?n) WHERE { ?s a :Sale }"}, "C", "96478"),
    ("run_sparql region labels", "run_sparql",
     {"query": "PREFIX skos: <http://www.w3.org/2004/02/skos/core#> "
               "PREFIX geo: <https://lakehouse.lab/olist/vocab/geo/> "
               "SELECT ?label WHERE { ?r skos:topConceptOf geo:scheme ; skos:prefLabel ?label . "
               "FILTER(lang(?label) = 'en') }"}, "C", "South"),
    ("run_sparql not offered in B", "run_sparql",
     {"query": "SELECT * WHERE { ?s ?p ?o } LIMIT 1"}, "B", "rror"),
]

failed = 0
for label, tool, args, condition, expect in CASES:
    out = call(tool, json.dumps(args), condition)
    ok = expect in out
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {label:42} {out[:110].replace(chr(10), ' | ')}")
print(f"\n{len(CASES) - failed}/{len(CASES)} tool checks passed.")
sys.exit(1 if failed else 0)
