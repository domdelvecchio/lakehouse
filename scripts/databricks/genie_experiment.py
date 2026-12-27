"""Phase 7 (optional): the ten experiment questions to Genie (just databricks-genie-experiment).

Asks the Genie space "Olist lakehouse (metric views and gold)" (genie.py --space gold, the
counterpart of the experiment's condition B) every question of experiment/questions.yaml,
N times (--repeats, default 3), each in a new conversation, and scores the answers with the
experiment's own scorer against the gold answers (gold_sql on the local lab, as in the
experiment; needs `just up`).

Genie answers with a result table rather than a submitted answer, so the table is read as
follows: for a single-value question, a one-row result; for a labelled question, every row,
with one text column as the label and one numeric column as the value. Each pairing of columns
is tried, and the answer counts as correct if one of them matches. That is more lenient than
the experiment, where the model submitted one answer. Every table, Genie's SQL and the columns
used are written to experiment/runs/genie-<time>.jsonl (git-ignored).

Usage: python genie_experiment.py [--repeats N] [--only q01,q05]
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

sys.path.insert(0, "/work/scripts/experiment")
import score  # noqa: E402
from genie import _is_number, find_space, result  # noqa: E402
from workspace import client  # noqa: E402

QUESTIONS = Path("/work/experiment/questions.yaml")
RUNS = Path("/work/experiment/runs")


def candidates(columns: list[str], rows: list[list]) -> list[tuple[str, dict]]:
    """Every way of reading the table as an answer: (description, answer dict)."""
    if not rows:
        return []
    numeric = [i for i in range(len(columns)) if all(r[i] is None or _is_number(r[i]) for r in rows)
               and any(r[i] is not None for r in rows)]
    text = [i for i in range(len(columns)) if i not in numeric] or list(range(len(columns)))
    out = []
    if len(rows) == 1:
        out += [(f"value={columns[v]}", {"value": float(rows[0][v])}) for v in numeric if rows[0][v] is not None]
    for lab in text:
        for v in numeric:
            if v == lab:
                continue
            out.append((f"label={columns[lab]}, value={columns[v]}",
                        {"rows": [{"label": str(r[lab]), "value": None if r[v] is None else float(r[v])} for r in rows]}))
    return out


def ask(w, space_id: str, text: str, tries: int = 3) -> dict:
    for attempt in range(tries):
        try:
            return result(w, space_id, text)
        except Exception as exc:  # noqa: BLE001 - Genie rate limits and timeouts: wait and retry
            if attempt == tries - 1:
                return {"sql": "", "columns": [], "rows": [], "text": f"error: {' '.join(str(exc).split())[:300]}"}
            time.sleep(30 * (attempt + 1))
    return {}


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--repeats", type=int, default=3)
    args.add_argument("--only", default="")
    opts = args.parse_args()
    questions = yaml.safe_load(QUESTIONS.read_text())["questions"]
    if opts.only:
        questions = [q for q in questions if q["id"] in opts.only.split(",")]
    w = client()
    space = find_space(w, "gold")
    if not space:
        sys.exit("No Genie space yet: run `just databricks-genie --space gold` first.")
    RUNS.mkdir(exist_ok=True)
    out = RUNS / f"genie-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}.jsonl"
    print(f"Genie space '{space.title}', {len(questions)} questions x {opts.repeats}; transcripts in {out}\n")
    total = right_all = 0
    with out.open("w", encoding="utf-8") as f:
        for q in questions:
            gold = score.gold_answer(q)
            right, notes = 0, []
            for rep in range(1, opts.repeats + 1):
                start = time.time()
                r = ask(w, space.space_id, q["text"])
                reading = next((how for how, a in candidates(r["columns"], r["rows"]) if score.score(a, gold, q)), None)
                right += reading is not None
                if reading is None:
                    shown = r["rows"][:3] if r["rows"] else (r["text"][:120] or "no table")
                    notes.append(f"rep {rep}: {len(r['rows'])} rows {r['columns']} {shown}")
                f.write(json.dumps({"question": q["id"], "repeat": rep, "correct": reading is not None,
                                    "reading": reading, "seconds": round(time.time() - start, 1), **r,
                                    "gold": gold}, ensure_ascii=False, default=str) + "\n")
                f.flush()
            total += opts.repeats
            right_all += right
            print(f"{q['id']} {q['kind']:<7} {right}/{opts.repeats}  {' '.join(q['text'].split())[:70]}")
            for n in notes[:2]:
                print(f"        {n[:220]}")
    print(f"\n{right_all}/{total} correct ({100 * right_all / total:.0f}%).")


if __name__ == "__main__":
    main()
