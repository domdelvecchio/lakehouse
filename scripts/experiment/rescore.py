"""Rescores stored answers with the current scorer and question settings (just experiment-rescore).

No model is called: each run's stored answer (answer_json) is scored again against its stored
gold answer (gold_json), with the tolerance and options the question file gives now. Used when
the scorer is corrected after a run; the report says so. The verdict given when the run was
made is kept in correct_initial (copied once, never overwritten); correct and answer_key take
the new values, and rescored_at records when.

Usage (tools container):
  python rescore.py --batch <batch_id> [--questions experiment/questions.yaml] [--dry-run]
"""
import argparse
import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
import results  # noqa: E402
import score  # noqa: E402
from lab import trino_cursor  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--batch", required=True)
    p.add_argument("--questions", default="/work/experiment/questions.yaml")
    p.add_argument("--dry-run", action="store_true", help="show the changes, write nothing")
    args = p.parse_args()

    questions = {q["id"]: q for q in yaml.safe_load(Path(args.questions).read_text(encoding="utf-8"))["questions"]}
    results.ensure_table()
    cur = trino_cursor("engineer")
    cur.execute(f"SELECT question_id, condition, repeat_no, correct, correct_initial, answer_json, gold_json "
                f"FROM {results.TABLE} WHERE batch_id = ? ORDER BY question_id, condition, repeat_no", [args.batch])
    rows = cur.fetchall()
    if not rows:
        sys.exit(f"No runs in batch {args.batch}")

    changed, totals = 0, {}
    for qid, cond, rep, old, initial, answer_json, gold_json in rows:
        answer = json.loads(answer_json) if answer_json else None
        new = score.score(answer, json.loads(gold_json), questions[qid])
        t = totals.setdefault(cond, [0, 0, 0])
        t[0] += bool(initial if initial is not None else old)
        t[1] += new
        t[2] += 1
        if new != old:
            changed += 1
            print(f"{qid} {cond} #{rep}: {old} -> {new}")
        if args.dry_run:
            continue
        w = trino_cursor("engineer")
        w.execute(f"UPDATE {results.TABLE} SET correct = ?, answer_key = ?, "
                  f"correct_initial = coalesce(correct_initial, correct), rescored_at = current_timestamp "
                  f"WHERE batch_id = ? AND question_id = ? AND condition = ? AND repeat_no = ?",
                  [new, score.answer_key(answer), args.batch, qid, cond, rep])
        w.fetchall()

    print(f"\n{changed} of {len(rows)} verdicts changed" + (" (dry run, nothing written)" if args.dry_run else ""))
    for cond in sorted(totals):
        first, now, n = totals[cond]
        print(f"  {cond}: {first}/{n} as first scored, {now}/{n} now")


if __name__ == "__main__":
    main()
