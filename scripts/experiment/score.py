"""Scoring: is the model's answer the gold answer?

Gold answers come from each question's `gold_sql`, run as the engineer:
  - one row, one column      -> a single number
  - rows of (label, value)   -> labelled numbers (e.g. one per region)

A number is correct within the question's relative tolerance (default 0.5%); when the gold
value is a whole number and `exact_counts` holds (default), it must match exactly.
A labelled answer is correct when it has the same labels (compared case-, accent- and
punctuation-insensitively, and through the SKOS vocabularies, so "South" matches "Sul" and
"São Paulo" matches "SP"; a month matches in any common form, "2017-07" = "July 2017") and
every value is correct. An identifier label with extra text ("bb50f2e2... (health_beauty)")
matches the identifier. Extra rows with value 0 are ignored. A missing answer is wrong.
"""
import functools
import json
import math
import re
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


MONTHS = {m: i for i, names in enumerate(
    [("jan", "january", "janeiro"), ("feb", "february", "fev", "fevereiro"), ("mar", "march", "marco"),
     ("apr", "april", "abr", "abril"), ("may", "mai", "maio"), ("jun", "june", "junho"),
     ("jul", "july", "julho"), ("aug", "august", "ago", "agosto"), ("sep", "sept", "september", "set", "setembro"),
     ("oct", "october", "out", "outubro"), ("nov", "november", "novembro"), ("dec", "december", "dez", "dezembro")],
    start=1) for m in names}


def _month(text: str) -> str | None:
    """A label that names a month, in any common form, as 'month:YYYY-MM'; otherwise None.

    2017-07, 2017-07-01, 2017-07-01 00:00:00, 2017/07, 07/2017, July 2017, Jul-2017, 2017 July.
    """
    t = str(text).strip().lower()
    if m := re.fullmatch(r"(\d{4})[-/.](\d{1,2})(?:[-/.]\d{1,2})?(?:[ t]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?)?", t):
        year, month = int(m[1]), int(m[2])
    elif m := re.fullmatch(r"(\d{1,2})[-/.](\d{4})", t):
        year, month = int(m[2]), int(m[1])
    elif m := re.fullmatch(r"([a-z]+)\.?[ ,\-/]*(\d{4})", t):
        year, month = int(m[2]), MONTHS.get(m[1], 0)
    elif m := re.fullmatch(r"(\d{4})[ ,\-/]*([a-z]+)", t):
        year, month = int(m[1]), MONTHS.get(m[2], 0)
    else:
        return None
    return f"month:{year:04d}-{month:02d}" if 1 <= month <= 12 else None


def _label(text: str) -> str:
    if month := _month(text):
        return month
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


ID_MIN_LENGTH = 16   # product and customer ids are 32 hex characters; region or month names are short


def _match_id(text, want: dict) -> str:
    """The label's key; an identifier decorated with extra text maps to the gold identifier.

    A model may label a product "bb50f2e2... (health_beauty)". When the label is not a gold
    label itself but contains exactly one gold label that is a long identifier, it is that
    identifier. Short labels (regions, months, "late") never match by containment.
    """
    key = _label(text)
    if key in want:
        return key
    plain = _plain(text)
    hits = [w for w in want
            if len(w) >= ID_MIN_LENGTH and not w.startswith(("http", "month:")) and w in plain]
    return hits[0] if len(hits) == 1 else key


def _is_zero(value) -> bool:
    try:
        return float(value) == 0.0
    except (TypeError, ValueError):
        return False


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
    got = {_match_id(r.get("label", ""), want): r.get("value") for r in answer.get("rows") or []}
    # A row the gold answer lacks is fine if its value is zero (e.g. a month with no sales listed as 0).
    got = {k: v for k, v in got.items() if k in want or not _is_zero(v)}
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
