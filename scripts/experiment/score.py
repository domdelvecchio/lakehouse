"""Scoring: is the model's answer the gold answer?

Gold answers come from each question's `gold_sql`, run as the engineer:
  - one row, one column      -> a single number
  - rows of (label, value)   -> labelled numbers (e.g. one per region)

A number is correct within the question's relative tolerance (default 0.5%); when the gold
value is a whole number and `exact_counts` holds (default), it must match exactly.
A labelled answer is correct when it has the same labels (compared case-, accent- and
punctuation-insensitively, and through the SKOS vocabularies, so "South" matches "Sul" and
"São Paulo" matches "SP") and every value is correct. A missing answer is wrong.
"""
import functools
import json
import math
import unicodedata
from pathlib import Path

from lab import trino_cursor

VOCAB = Path("/work/ontology/vocab")


def gold_answer(question: dict) -> dict:
    cur = trino_cursor("engineer")
    cur.execute(question["gold_sql"])
    rows = cur.fetchall()
    if len(rows) == 1 and len(rows[0]) == 1:
        return {"value": float(rows[0][0]), "rows": []}
    if rows and all(len(r) == 2 for r in rows):
        return {"value": None, "rows": [{"label": str(r[0]), "value": float(r[1])} for r in rows]}
    raise ValueError(f"{question['id']}: gold_sql must return one value, or (label, value) rows")


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return "".join(ch for ch in text.lower() if ch.isalnum())


@functools.cache
def _synonyms() -> dict[str, str]:
    """Every label of a SKOS concept (English, Portuguese, notation) -> the concept.

    Gold labels come from gold (Portuguese region names, state codes, source category names),
    while the ontology speaks English; the same region named either way is the same label.
    A label shared by two concepts is left out rather than guessed.
    """
    import rdflib
    from rdflib.namespace import SKOS
    g = rdflib.Graph()
    for ttl in VOCAB.glob("*.ttl"):
        g.parse(ttl)
    seen: dict[str, set[str]] = {}
    for prop in (SKOS.prefLabel, SKOS.altLabel, SKOS.notation):
        for concept, _, text in g.triples((None, prop, None)):
            seen.setdefault(_plain(text), set()).add(str(concept))
    return {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}


def _label(text: str) -> str:
    key = _plain(text)
    return _synonyms().get(key, key)


def _close(got, want: float, tolerance: float, exact_counts: bool) -> bool:
    if got is None or (isinstance(got, float) and math.isnan(got)):
        return False
    got = float(got)
    if exact_counts and float(want).is_integer():
        return abs(got - want) < 0.5
    if want == 0:
        return abs(got) < 1e-9
    return abs(got - want) / abs(want) <= tolerance


def score(answer: dict | None, gold: dict, question: dict) -> bool:
    if not answer:
        return False
    tol = float(question.get("tolerance", 0.005))
    exact = bool(question.get("exact_counts", True))
    if gold["value"] is not None:
        value = answer.get("value")
        if value is None and len(answer.get("rows") or []) == 1:   # a single number given as one row
            value = answer["rows"][0].get("value")
        return _close(value, gold["value"], tol, exact)
    want = {_label(r["label"]): r["value"] for r in gold["rows"]}
    got = {_label(r.get("label", "")): r.get("value") for r in answer.get("rows") or []}
    return set(got) == set(want) and all(_close(got[k], v, tol, exact) for k, v in want.items())


def answer_key(answer: dict | None) -> str:
    """A normalised form of an answer, to see whether repeated runs agree (4 significant digits)."""
    if not answer:
        return "no answer"
    def num(x):
        return "none" if x is None else f"{float(x):.4g}"
    if answer.get("rows"):
        return json.dumps(sorted((_label(r.get("label", "")), num(r.get("value"))) for r in answer["rows"]))
    return num(answer.get("value"))
