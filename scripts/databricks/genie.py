"""Phase 7 (optional): a Genie space over the metric views (just databricks-genie), and a check (--ask).

The space "Olist lakehouse (metric views)" uses the five Unity Catalog metric views in
lakehouse.metrics and nothing else, the Databricks counterpart of the experiment's condition B
(metrics layer). Its instructions are generated from the Databricks semantic manifest:
  - answer with the views' measures, which carry the business definitions
  - every ratio metric that spans two semantic models (it has no metric view, see
    scripts/semantic/metric_views.py) is spelled out as MetricFlow defines it
and, from the ontology's SKOS vocabulary, the data's Portuguese region names with their English
labels (without it Genie filtered the South as LIKE '%south%' and found nothing).
Re-running updates the space in place (found by title).

--ask [--repeats N] puts the reference questions to Genie through the conversation API, N times
each (default 1), and compares its answer (the first value of the query result) with the
reference value. Genie is a language model, so this checks its behaviour, not the data.
"""
import json
import sys
import uuid
from pathlib import Path

from workspace import CATALOG, Warehouse, client

TITLE = "Olist lakehouse (metric views)"
MANIFEST = Path("/work/dbt/target-databricks/semantic_manifest.json")
VOCAB = Path("/work/ontology/vocab/geography.ttl")
VIEWS = ["mv_customer_sales", "mv_order_items", "mv_orders", "mv_payments", "mv_reviews"]
SAMPLE_QUESTIONS = [
    "What was revenue by customer region?",
    "How many late deliveries were there per month in 2018?",
    "How many repeat customers are in each region?",
]
# question -> (reference value, relative tolerance)
ASK = {
    "What is the total revenue?": (13221498.11, 0.0005),
    "How many sales were there in total?": (96478, 0),
    "How many late deliveries were there in total?": (6534, 0),
    "How many repeat customers are there?": (2801, 0),
    "How many repeat customers are in the South region?": (391, 0),
    "What is the average order value overall?": (13221498.11 / 96478, 0.0005),
}


def instructions() -> list[str]:
    manifest = json.loads(MANIFEST.read_text())
    home = {m["name"]: sm["name"] for sm in manifest["semantic_models"] for m in sm["measures"]}
    metrics = {m["name"]: m for m in manifest["metrics"]}
    text = [
        "Answer with the measures of the metric views, using MEASURE(<name>). Each measure carries the "
        "lab's business definition (for example, revenue is GMV: item prices of delivered orders; a sale is "
        "a delivered order; a customer is a person, customer_unique_id). Do not rebuild these definitions "
        "from columns."
    ]
    for m in metrics.values():
        if m["type"] != "ratio":
            continue
        num, den = (metrics[m["type_params"][s]["name"]] for s in ("numerator", "denominator"))
        num_home, den_home = (home[x["type_params"]["measure"]["name"]] for x in (num, den))
        if num_home != den_home:
            text.append(f"{m['label']} ({m['name']}): {m['description'].strip()} Compute it as "
                        f"MEASURE({num['name']}) from {CATALOG}.metrics.mv_{num_home} divided by "
                        f"MEASURE({den['name']}) from {CATALOG}.metrics.mv_{den_home}, over the same filters.")
    if "--no-vocab" not in sys.argv:   # for comparison: the space without the vocabulary
        text.append(region_labels())
    return text


def region_labels() -> str:
    """From the SKOS vocabulary (ontology/vocab/geography.ttl): the data's Portuguese region names."""
    from rdflib import Graph
    from rdflib.namespace import SKOS
    g = Graph().parse(VOCAB)
    pairs = []
    for concept in sorted({s for s in g.subjects() if "/region/" in str(s)}):
        labels = {o.language: str(o) for o in g.objects(concept, SKOS.prefLabel)}
        pairs.append(f"{labels['pt']} ({labels['en']})")
    return ("Region names (customer__region_name, seller__region_name) are stored in Portuguese: "
            + ", ".join(pairs) + ". Filter on the Portuguese value, e.g. the South is 'Sul'.")


def space_definition() -> str:
    new_id = lambda: uuid.uuid4().hex  # noqa: E731
    return json.dumps({
        "version": 2,
        "config": {"sample_questions": [{"id": new_id(), "question": [q]} for q in SAMPLE_QUESTIONS]},
        "data_sources": {"tables": [{"identifier": f"{CATALOG}.metrics.{v}"} for v in VIEWS]},
        # Genie takes one text instruction; its content is a list of paragraphs.
        "instructions": {"text_instructions": [{"id": new_id(), "content": [t + "\n" for t in instructions()]}]},
    })


def find_space(w):
    token = None
    while True:
        page = w.genie.list_spaces(page_token=token)
        for s in page.spaces or []:
            if s.title == TITLE:
                return s
        token = page.next_page_token
        if not token:
            return None


def setup(w) -> None:
    wh = Warehouse(w)
    warehouse_id = wh.http_path.rsplit("/", 1)[1]
    wh.close()
    description = ("The Olist lakehouse's metrics, through the Unity Catalog metric views generated from "
                   "the MetricFlow semantic models (github.com/domdelvecchio/lakehouse).")
    existing = find_space(w)
    if existing:
        w.genie.update_space(existing.space_id, serialized_space=space_definition(), title=TITLE,
                             description=description, warehouse_id=warehouse_id)
        print(f"Updated Genie space '{TITLE}' ({existing.space_id})")
    else:
        s = w.genie.create_space(warehouse_id=warehouse_id, serialized_space=space_definition(),
                                 title=TITLE, description=description)
        print(f"Created Genie space '{TITLE}' ({s.space_id})")
    print(f"Data: {', '.join(VIEWS)}; {len(instructions())} generated instructions; "
          f"open it in the workspace under Genie.")


def answer(w, space_id: str, question: str):
    msg = w.genie.start_conversation_and_wait(space_id, question)
    for att in msg.attachments or []:
        if att.query:
            res = w.genie.get_message_attachment_query_result(space_id, msg.conversation_id, msg.message_id,
                                                              att.attachment_id)
            rows = res.statement_response.result.data_array or []
            values = [c for c in (rows[0] if rows else []) if c is not None]
            numeric = [float(c) for c in values if _is_number(c)]
            return (numeric[0] if numeric else None), len(rows), att.query.query
        if att.text:
            return None, 0, att.text.content
    return None, 0, ""


def _is_number(value) -> bool:
    try:
        float(value)
        return True
    except (TypeError, ValueError):
        return False


def ask(w) -> None:
    space = find_space(w)
    if not space:
        sys.exit("No Genie space yet: run `just databricks-genie` first.")
    repeats = int(sys.argv[sys.argv.index("--repeats") + 1]) if "--repeats" in sys.argv else 1
    passed = total = 0
    for question, (expected, tol) in ASK.items():
        right, wrong = 0, []
        for _ in range(repeats):
            try:
                got, rows, sql = answer(w, space.space_id, question)
            except Exception as exc:  # noqa: BLE001 - report and continue
                got, rows, sql = None, 0, f"error: {' '.join(str(exc).split())[:200]}"
            if got is not None and rows == 1 and abs(got - expected) <= max(tol * abs(expected), 1e-9):
                right += 1
            else:
                wrong.append((got, rows, sql))
        passed, total = passed + right, total + repeats
        print(f"{'ok  ' if right == repeats else 'FAIL'} {question:<52} {right}/{repeats} "
              f"expected {round(expected, 2)}")
        for got, rows, sql in wrong[:1]:
            print(f"       got {got} ({rows} rows): {' '.join(sql.split())[:300]}")
    print(f"\n{passed}/{total} Genie answers match the reference values.")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    workspace = client()
    ask(workspace) if "--ask" in sys.argv else setup(workspace)
