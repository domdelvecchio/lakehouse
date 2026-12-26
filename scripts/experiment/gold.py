"""Prints each question's gold answer (from its gold_sql), for review before a run.

Usage: python gold.py [questions file]   (default experiment/questions.yaml)
"""
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
import score  # noqa: E402

path = Path(sys.argv[1] if len(sys.argv) > 1 else "/work/experiment/questions.yaml")
questions = yaml.safe_load(path.read_text(encoding="utf-8"))["questions"]
if not questions:
    sys.exit(f"No questions in {path}")
ids = [q["id"] for q in questions]
if len(set(ids)) != len(ids):
    sys.exit("Question ids are not unique")
for q in questions:
    gold = score.gold_answer(q)
    print(f"{q['id']} ({q.get('kind', '?')}): {' '.join(q['text'].split())}")
    if gold["value"] is not None:
        print(f"     gold: {gold['value']:,.2f}")
    else:
        for r in gold["rows"]:
            print(f"     {r['label']:<30} {r['value']:,.2f}")
print(f"\n{len(questions)} questions, all gold queries run.")
