"""Writes experiment/report.md from lake_engineer.experiment.runs: accuracy and consistency per
model and condition, and the per-question results.

  accuracy     correct conversations / all conversations
  questions    questions answered correctly in the majority of their repeats
  consistency  share of questions whose repeats all gave the same answer (4 significant digits)
  cost, time   totals and medians from the API's usage; cost per correct answer = total / correct

Usage: python report.py [--batch BATCH_ID ...]   (default: the latest batch of each model)
"""
import argparse
from collections import defaultdict
from pathlib import Path

from lab import trino_cursor

OUT = Path("/work/experiment/report.md")


def fetch(batches: list[str]) -> list[dict]:
    cur = trino_cursor("engineer")
    if batches:
        where = "batch_id in (" + ", ".join("?" for _ in batches) + ")"
        params = batches
    else:   # the latest batch of each model, excluding dry runs
        where = """batch_id in (select max_by(batch_id, started_at) from lake_engineer.experiment.runs
                   where question_kind <> 'dryrun' group by model_label)"""
        params = []
    cur.execute(f"select * from lake_engineer.experiment.runs where {where}", params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--batch", nargs="*", default=[])
    rows = fetch(p.parse_args().batch)
    if not rows:
        raise SystemExit("No runs found.")
    groups = defaultdict(list)
    for r in rows:
        groups[(r["model_label"], r["model"], r["condition"])].append(r)
    rescored = any(r.get("rescored_at") for r in rows)

    def first(r):   # the verdict given when the run was made
        return r["correct_initial"] if r.get("correct_initial") is not None else r["correct"]

    out = ["# AI experiment results", "",
           f"Batches: {', '.join(sorted({r['batch_id'] for r in rows}))}. "
           f"Layers: {', '.join(sorted({r['layers_version'] for r in rows}))}. "
           f"Questions: {', '.join(sorted({r['question_set'] for r in rows}))}.", ""]
    if rescored:
        out += ["Rescored after the run with a corrected scorer (`just experiment-rescore`; no model calls). "
                "\"First scored\" is the verdict given when the run was made; docs/REPORT.md gives the reasons.", ""]
    out += ["| Model | Condition | Accuracy |" + (" First scored |" if rescored else "")
            + " Questions right (majority) | Consistency | Tool calls (median) | Cost per correct answer | Cost | Median time |",
            "| --- | --- | --- |" + (" --- |" if rescored else "") + " --- | --- | --- | --- | --- | --- |"]
    by_question = defaultdict(dict)
    for (label, model, cond), rs in sorted(groups.items()):
        per_q = defaultdict(list)
        for r in rs:
            per_q[r["question_id"]].append(r)
        right = sum(1 for q in per_q.values() if sum(r["correct"] for r in q) * 2 > len(q))
        consistent = sum(1 for q in per_q.values() if len({r["answer_key"] for r in q}) == 1)
        calls = sorted(r["tool_calls"] or 0 for r in rs)
        secs = sorted(r["seconds"] or 0 for r in rs)
        cost = sum(r["cost_usd"] or 0 for r in rs)
        n_right, n_first = sum(r["correct"] for r in rs), sum(first(r) for r in rs)
        first_cell = f" {n_first}/{len(rs)} ({100 * n_first / len(rs):.0f}%) |" if rescored else ""
        out.append(f"| {label} (`{model}`) | {cond} | {n_right}/{len(rs)} ({100 * n_right / len(rs):.0f}%) |"
                   f"{first_cell} {right}/{len(per_q)} | "
                   f"{consistent}/{len(per_q)} | {calls[len(calls) // 2]} | "
                   f"{f'${cost / n_right:.3f}' if n_right else 'n/a'} | ${cost:.2f} | {secs[len(secs) // 2]:.0f}s |")
        for qid, q in per_q.items():
            now, was = sum(r["correct"] for r in q), sum(first(r) for r in q)
            by_question[(label, qid, q[0]["question_kind"])][cond] = (
                f"{now}/{len(q)}" + (f" (was {was}/{len(q)})" if now != was else ""))
    conds = sorted({c for (_, _, c) in groups})
    out += ["", "## Per question (correct repeats)", "",
            "| Model | Question | Kind | " + " | ".join(conds) + " |",
            "| --- | --- | --- | " + " | ".join("---" for _ in conds) + " |"]
    for (label, qid, kind), cells in sorted(by_question.items()):
        out.append(f"| {label} | {qid} | {kind} | " + " | ".join(cells.get(c, "") for c in conds) + " |")
    OUT.write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))
    print(f"\nWritten to {OUT}")


if __name__ == "__main__":
    main()
