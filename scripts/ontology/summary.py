"""Writes ontology/summary.md: the ontology as plain text for an AI model (phase 6, condition C).

Generated from olist.ttl, the SKOS files and metrics.ttl, so it cannot drift from them:
classes with their definitions, properties with domain and range, the vocabularies, the
metrics and what they measure, and the saved SPARQL queries as examples.

Run: just ontology
"""
import sys
from pathlib import Path

from rdflib import Graph, Namespace
from rdflib.namespace import OWL, RDF, RDFS, SKOS

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else "/work/ontology")
O = Namespace("https://lakehouse.lab/olist/ontology#")


def short(g: Graph, node) -> str:
    return g.namespace_manager.normalizeUri(node) if node is not None else ""


def en(g: Graph, node, prop) -> str:
    values = [v for v in g.objects(node, prop) if getattr(v, "language", None) in ("en", None)]
    return " ".join(str(values[0]).split()) if values else ""


def main() -> None:
    g = Graph().parse(ROOT / "olist.ttl")
    for f in ("vocab/categories.ttl", "vocab/geography.ttl", "metrics.ttl"):
        g.parse(ROOT / f)
    g.bind("", O)
    out = ["# Olist ontology: summary",
           "",
           "Generated from ontology/olist.ttl and the files it uses (`just ontology`). Do not edit by hand.",
           "",
           "SPARQL endpoint: Ontop over the lake (no data copied). Prefixes: "
           "`: <https://lakehouse.lab/olist/ontology#>`, `skos: <http://www.w3.org/2004/02/skos/core#>`, "
           "`xsd: <http://www.w3.org/2001/XMLSchema#>`. Subclasses are inferred: a `:Sale` is also an `:Order`.",
           "", "## Classes", ""]
    for c in sorted(g.subjects(RDF.type, OWL.Class), key=str):
        parents = ", ".join(short(g, p) for p in g.objects(c, RDFS.subClassOf))
        same = ", ".join(short(g, p) for p in g.objects(c, OWL.equivalentClass))
        extra = "; ".join(x for x in (parents and f"subclass of {parents}", same and f"same as {same}") if x)
        out.append(f"- **{short(g, c)}**{f' ({extra})' if extra else ''}: {en(g, c, RDFS.comment)}")
    for kind, title in ((OWL.ObjectProperty, "Relationships"), (OWL.DatatypeProperty, "Attributes")):
        out += ["", f"## {title}", ""]
        for p in sorted(g.subjects(RDF.type, kind), key=str):
            dom, rng = short(g, g.value(p, RDFS.domain)), short(g, g.value(p, RDFS.range))
            comment = en(g, p, RDFS.comment)
            out.append(f"- `{short(g, p)}` ({dom or 'any'} → {rng or 'any'}){f': {comment}' if comment else ''}")
    out += ["", "## Vocabularies (SKOS)", ""]
    for scheme in sorted(g.subjects(RDF.type, SKOS.ConceptScheme), key=str):
        concepts = list(g.subjects(SKOS.inScheme, scheme))
        top = sorted(en(g, c, SKOS.prefLabel) for c in g.subjects(SKOS.topConceptOf, scheme))
        out.append(f"- `{short(g, scheme)}` {en(g, scheme, SKOS.prefLabel)}: {len(concepts)} concepts.")
        if len(top) <= 10:
            out.append(f"  Top concepts (English `skos:prefLabel`; Portuguese labels too): {', '.join(top)}. "
                       "States have their region as `skos:broader`.")
        else:
            out.append(f"  `skos:prefLabel` in English and Portuguese, `skos:notation` is the source name "
                       f"(e.g. {', '.join(top[:5])}, ...).")
    out += ["", "## Metrics (from the metrics layer)", "",
            "Each metric is also in the graph as a `:Metric` with `rdfs:label`, `rdfs:comment`, "
            "`:sqlExpression` and `:measures`.", ""]
    for m in sorted(g.subjects(RDF.type, O.Metric), key=str):
        out.append(f"- `{g.value(m, SKOS.notation)}` ({en(g, m, RDFS.label)}, measures "
                   f"{short(g, g.value(m, O.measures))}): {en(g, m, RDFS.comment)}")
    out += ["", "## Example queries", ""]
    for q in sorted((ROOT / "queries").glob("*.rq")):
        lines = q.read_text(encoding="utf-8").splitlines()
        title = lines[0].lstrip("# ").strip()
        body = "\n".join(l for l in lines if not l.startswith(("#", "PREFIX")))
        out += [f"{title}", "", "```sparql", body.strip(), "```", ""]
    (ROOT / "summary.md").write_text("\n".join(out), encoding="utf-8")
    print(f"ok   summary.md ({len(out)} lines)")


if __name__ == "__main__":
    main()
