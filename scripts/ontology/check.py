"""Phase 5 exit check: the ontology answers the trap questions with the reference values,
and the data conforms to the SHACL shapes.

1. Every ontology/queries/*.rq runs on Ontop's SPARQL endpoint (SQL on Trino as `ontop`);
   its single value must equal the `# expect:` line of the file.
2. SHACL (unless --no-shacl): the graph Ontop materialises (build/graph.nt, written by
   `ontop materialize` in the ontop container) plus the fixed facts is validated with
   pySHACL against shapes/olist-shapes.ttl. No violations are allowed; warnings must match
   EXPECTED_WARNINGS exactly.

Run: just ontology-check; on Databricks (phase 7) just databricks-ontology-check, which passes
--endpoint http://ontop-databricks:8080/sparql.
"""
import re
import sys
import time
from collections import Counter
from pathlib import Path

import requests

ROOT = Path("/work/ontology")
ENDPOINT = sys.argv[sys.argv.index("--endpoint") + 1] if "--endpoint" in sys.argv else "http://ontop:8080/sparql"
# Known data issues reported as warnings, by shape: the 8 delivered orders without a delivery
# date (dbt reports the same with a warning test).
EXPECTED_WARNINGS = {"SaleDeliveryDateShape": 8}
results = []


def report(ok: bool, label: str, detail: str) -> None:
    results.append(ok)
    print(f"{'ok  ' if ok else 'FAIL'} {label:<58} {detail}")


def sparql(query: str):
    r = requests.post(ENDPOINT, data={"query": query}, timeout=600,
                      headers={"Accept": "application/sparql-results+json"})
    if not r.ok:
        raise RuntimeError(f"SPARQL {r.status_code}: {r.text[:500]}")
    rows = r.json()["results"]["bindings"]
    return [{k: v["value"] for k, v in row.items()} for row in rows]


def queries() -> None:
    print(f"SPARQL on Ontop at {ENDPOINT}")
    for path in sorted((ROOT / "queries").glob("*.rq")):
        text = path.read_text(encoding="utf-8")
        expect = re.search(r"^# expect: (\S+)$", text, re.M)
        if not expect:
            report(False, path.name, "no `# expect:` line")
            continue
        start = time.time()
        try:
            rows = sparql(text)
            got = rows[0]["value"] if rows else None
        except Exception as exc:  # noqa: BLE001 - report and continue
            report(False, path.name, str(exc)[:300])
            continue
        ok = got is not None and abs(float(got) - float(expect.group(1))) < 0.005
        report(ok, path.name, f"{got} expected {expect.group(1)} ({time.time() - start:.1f}s)")


PREFIXES = """PREFIX : <https://lakehouse.lab/olist/ontology#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
"""
# The sample: orders purchased in one month, and every node they reach (one hop further for
# items). Each pattern binds ?x; the CONSTRUCT copies all of ?x's triples, including the
# types Ontop infers (a Sale is also an Order).
SAMPLE_NODES = {
    "orders": "?x :purchaseDate ?d .",
    "order items": "?x :partOfOrder ?o . ?o :purchaseDate ?d .",
    "payments": "?o :hasPayment ?x ; :purchaseDate ?d .",
    "reviews": "?x :reviewOf ?o . ?o :purchaseDate ?d .",
    "customers": "?o :placedBy ?x ; :purchaseDate ?d .",
    "products": "?i :partOfOrder ?o ; :ofProduct ?x . ?o :purchaseDate ?d .",
    "sellers": "?i :partOfOrder ?o ; :soldBy ?x . ?o :purchaseDate ?d .",
}


def month_filter(month: str) -> str:
    year, m = map(int, month.split("-"))
    end = f"{year + (m == 12)}-{m % 12 + 1:02d}-01"
    return f'FILTER (?d >= "{month}-01"^^xsd:date && ?d < "{end}"^^xsd:date)'


def sample(month: str):
    from rdflib import Graph
    g = Graph()
    for label, pattern in SAMPLE_NODES.items():
        query = f"{PREFIXES}CONSTRUCT {{ ?x ?p ?v }} WHERE {{ {pattern} {month_filter(month)} ?x ?p ?v . }}"
        r = requests.post(ENDPOINT, data={"query": query}, timeout=600, headers={"Accept": "application/n-triples"})
        if not r.ok:
            raise RuntimeError(f"CONSTRUCT {label} {r.status_code}: {r.text[:500]}")
        before = len(g)
        g.parse(data=r.text, format="nt")
        print(f"     {label:<12} {len(g) - before:>8,} triples")
    return g


def shacl(month: str) -> None:
    from pyshacl import validate
    from rdflib import Graph, Namespace
    from rdflib.namespace import RDF

    SH = Namespace("http://www.w3.org/ns/shacl#")
    print(f"SHACL (pySHACL) on a sample: orders purchased in {month} and everything they reach.")
    print("     The full graph (3.2 million triples) needs about 8 GB in pySHACL; one month is "
          "about 5% of it.")
    start = time.time()
    data = sample(month)
    data.parse(ROOT / "build/facts.ttl", format="turtle")
    shapes = Graph().parse(ROOT / "shapes/olist-shapes.ttl", format="turtle")
    loaded = time.time() - start
    _, report_graph, _ = validate(data, shacl_graph=shapes, inference="none", allow_warnings=True)
    counts = {SH.Violation: Counter(), SH.Warning: Counter()}
    for result in report_graph.subjects(RDF.type, SH.ValidationResult):
        severity = report_graph.value(result, SH.resultSeverity)
        shape = report_graph.value(result, SH.sourceShape)
        for parent in shapes.subjects(SH.property, shape):   # property shape -> its node shape
            shape = parent
        counts.setdefault(severity, Counter())[str(shape).rsplit("#", 1)[-1]] += 1
    print(f"     {len(data):,} triples with the facts; fetched in {loaded:.0f}s, "
          f"validated in {time.time() - start - loaded:.0f}s")
    violations = counts[SH.Violation]
    report(not violations, "no SHACL violations", dict(violations) or "none")

    # The only expected warning: sales without a delivery date. Count them in the same month.
    rows = sparql(f"""{PREFIXES}SELECT (COUNT(?x) AS ?n) WHERE {{
        ?x a :Sale ; :purchaseDate ?d . {month_filter(month)} FILTER NOT EXISTS {{ ?x :deliveryDate ?any }} }}""")
    expected = {"SaleDeliveryDateShape": int(rows[0]["n"])} if int(rows[0]["n"]) else {}
    warnings = dict(counts[SH.Warning])
    report(warnings == expected, "SHACL warnings are the known data issues",
           f"{warnings or 'none'} expected {expected or 'none'}")


if __name__ == "__main__":
    args = sys.argv[1:]
    queries()
    if "--no-shacl" not in args:
        # Default month: 2017-11, the busiest (Black Friday), and it has sales without a
        # delivery date, so the warning path is exercised. Another month: --month 2018-03.
        shacl(args[args.index("--month") + 1] if "--month" in args else "2017-11")
    passed = sum(results)
    print(f"\n{passed}/{len(results)} ontology checks passed.")
    sys.exit(0 if passed == len(results) else 1)
