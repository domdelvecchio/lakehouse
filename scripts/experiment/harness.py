"""The AI experiment harness: asks each question under each condition, several times, and
records every conversation.

For every (question, condition, repeat): one conversation with the model through an
OpenAI-compatible API (OpenRouter; Ollama works the same way). The system message is
experiment/contexts/<condition>.md; the user message is the question. The model calls tools
(tools.py) until it calls submit_answer, or until max_tool_calls is reached, when it is
asked once more and must submit. The answer is scored against the question's gold SQL
(score.py) and one row is written to lake_engineer.experiment.runs; the full transcript is
saved under experiment/runs/<batch>/.

Usage (tools container):
  python harness.py --model strong [--conditions A,B,C] [--repeats 3] [--only q01,q02]
                    [--questions experiment/questions.yaml] [--workers 3]
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import yaml
from openai import OpenAI

sys.path.insert(0, str(Path(__file__).parent))
import results  # noqa: E402
import score  # noqa: E402
import tools  # noqa: E402

ROOT = Path("/work/experiment")


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def answer_problem(answer) -> str | None:
    """What makes an answer break submit_answer's schema, or None. Hosted models keep to the schema;
    Ollama passes it on without enforcing it, and gpt-oss sometimes names the row keys itself."""
    if not isinstance(answer, dict):
        return "the arguments are not a JSON object"
    value = answer.get("value")
    if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
        return "`value` must be a number or null"
    rows = answer.get("rows") or []
    if not isinstance(rows, list):
        return "`rows` must be a list"
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"label", "value"} or isinstance(row["value"], bool) \
                or not isinstance(row["value"], (int, float)):
            return "each row must be exactly {\"label\": <text>, \"value\": <number>}"
    return None


ANSWER_RETRIES = 2   # a schema-breaking answer is sent back this many times before it is recorded as it is


def converse(client: OpenAI, model: dict, settings: dict, condition: str, question: dict) -> dict:
    """One conversation. Returns the answer (or None), counters and the transcript."""
    messages = [{"role": "system", "content": (ROOT / "contexts" / f"{condition}.md").read_text(encoding="utf-8")},
                {"role": "user", "content": question["text"].strip()}]
    extra = {"usage": {"include": True}}
    if model.get("provider"):
        extra["provider"] = model["provider"]
    params = {"model": model["id"], "tools": tools.TOOLS[condition], "extra_body": extra}
    if model.get("temperature") is not None:
        params["temperature"] = model["temperature"]
    if model.get("max_tokens"):
        params["max_tokens"] = model["max_tokens"]
    stats = {"tool_calls": 0, "sql_calls": 0, "metric_calls": 0, "sparql_calls": 0, "tool_errors": 0,
             "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0}
    served = set()   # providers OpenRouter actually routed to (the response's `provider` field)
    kinds = {"run_sql": "sql_calls", "query_metric": "metric_calls", "run_sparql": "sparql_calls"}
    answer, nudged, forced = None, False, False
    rejected, last_candidate = 0, None
    max_calls = int(settings.get("max_tool_calls", 15))
    for _ in range(max_calls + 6):
        if stats["tool_calls"] >= max_calls and not forced:
            messages.append({"role": "user", "content": "Tool call limit reached. Call submit_answer now "
                             "with your best answer."})
            params["tool_choice"] = {"type": "function", "function": {"name": "submit_answer"}}
            forced = True
        resp = client.chat.completions.create(messages=messages, **params)
        if (resp.model_extra or {}).get("provider"):
            served.add(resp.model_extra["provider"])
        stats["served_by"] = ",".join(sorted(served)) or None
        usage = resp.usage
        if usage:
            stats["prompt_tokens"] += usage.prompt_tokens or 0
            stats["completion_tokens"] += usage.completion_tokens or 0
            stats["cost_usd"] += float((usage.model_extra or {}).get("cost") or 0)
        msg = resp.choices[0].message
        entry = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            entry["tool_calls"] = [{"id": c.id, "type": "function",
                                    "function": {"name": c.function.name, "arguments": c.function.arguments}}
                                   for c in msg.tool_calls]
        messages.append(entry)
        if not msg.tool_calls:
            if nudged or forced:
                break
            messages.append({"role": "user", "content": "Please call submit_answer with your final answer."})
            nudged = True
            continue
        for c in msg.tool_calls:
            name = c.function.name
            if name == "submit_answer":
                try:
                    candidate = json.loads(c.function.arguments or "{}")
                except json.JSONDecodeError:
                    candidate = None
                problem = answer_problem(candidate)
                if problem and rejected < ANSWER_RETRIES:
                    rejected += 1
                    stats["tool_errors"] += 1
                    last_candidate = candidate if candidate is not None else last_candidate
                    messages.append({"role": "tool", "tool_call_id": c.id, "content":
                                     f"Error: answer not recorded: {problem}. Call submit_answer again."})
                    continue
                answer = candidate
                messages.append({"role": "tool", "tool_call_id": c.id, "content": "Answer recorded."})
                continue
            stats["tool_calls"] += 1
            if name in kinds:
                stats[kinds[name]] += 1
            result = tools.call(name, c.function.arguments, condition)
            if result.startswith("Error"):
                stats["tool_errors"] += 1
            messages.append({"role": "tool", "tool_call_id": c.id, "content": result})
        if answer is not None:
            break
    if answer is None:
        answer = last_candidate   # never resubmitted: score what it did submit
    return {"answer": answer, "stats": stats, "messages": messages}


def run_one(client, model_key, model, settings, condition, question, gold, repeat, batch, meta) -> dict:
    started = dt.datetime.now(dt.timezone.utc)
    t0 = time.time()
    error, outcome = None, {"answer": None, "stats": {}, "messages": []}
    try:
        outcome = converse(client, model, settings, condition, question)
    except Exception as exc:  # noqa: BLE001 - an API failure is recorded, not fatal to the batch
        error = f"{type(exc).__name__}: {exc}"[:2000]
    answer = outcome["answer"]
    transcript = ROOT / "runs" / batch / model_key / condition / f"{question['id']}-{repeat}.json"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    transcript.write_text(json.dumps({"question": question, "gold": gold, "answer": answer, "error": error,
                                      "messages": outcome["messages"]}, ensure_ascii=False, indent=1),
                          encoding="utf-8")
    row = {"batch_id": batch, "started_at": started.isoformat(), "model": model["id"],
           "model_label": model_key, "provider": json.dumps(model.get("provider") or {}),
           "condition": condition, "question_set": meta["question_set"], "question_id": question["id"],
           "question_kind": question.get("kind", ""), "repeat_no": repeat,
           "layers_version": meta["layers_version"], "submitted": answer is not None,
           "correct": score.score(answer, gold, question), "answer_json": json.dumps(answer, ensure_ascii=False),
           "answer_key": score.answer_key(answer), "gold_json": json.dumps(gold, ensure_ascii=False),
           "explanation": (answer or {}).get("explanation"), "seconds": round(time.time() - t0, 1),
           "error": error, "transcript": str(transcript.relative_to(ROOT)), **outcome["stats"]}
    results.insert(row)
    return row


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True, help="a key of experiment/models.yaml")
    p.add_argument("--conditions", default="A,B,C")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--only", default="", help="comma-separated question ids")
    p.add_argument("--questions", default=str(ROOT / "questions.yaml"))
    p.add_argument("--workers", type=int, default=None, help="parallel conversations (default: the model's "
                   "`workers` in models.yaml, else 3)")
    args = p.parse_args()

    config = load_yaml(ROOT / "models.yaml")
    model, settings = config["models"][args.model], config.get("settings", {})
    key_env = model.get("api_key_env", "OPENROUTER_API_KEY")
    if key_env:
        key = os.environ.get(key_env, "")
        if not key:
            sys.exit(f"{key_env} is not set in .env")
    else:
        key = "none"   # a local server (Ollama) takes no key, but the client needs a value
    client = OpenAI(base_url=model.get("base_url", "https://openrouter.ai/api/v1"), api_key=key,
                    max_retries=4, timeout=model.get("timeout", 300))
    qpath = Path(args.questions)
    questions = load_yaml(qpath)["questions"]
    if args.only:
        wanted = set(args.only.split(","))
        questions = [q for q in questions if q["id"] in wanted]
    conditions = args.conditions.split(",")
    meta = {"question_set": f"{qpath.name}@{hashlib.sha256(qpath.read_bytes()).hexdigest()[:12]}",
            "layers_version": os.environ.get("LAYERS_VERSION", "unknown")}
    batch = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]

    results.ensure_table()
    golds = {q["id"]: score.gold_answer(q) for q in questions}
    jobs = [(c, q, r) for q in questions for c in conditions for r in range(1, args.repeats + 1)]
    print(f"batch {batch}: model {model['id']}, {len(questions)} questions x {len(conditions)} conditions "
          f"x {args.repeats} repeats = {len(jobs)} conversations; layers {meta['layers_version']}")
    totals = {"correct": 0, "cost": 0.0}
    with ThreadPoolExecutor(max_workers=args.workers or model.get("workers", 3)) as pool:
        futures = [pool.submit(run_one, client, args.model, model, settings, c, q, golds[q["id"]], r, batch, meta)
                   for c, q, r in jobs]
        for f in as_completed(futures):
            row = f.result()
            totals["correct"] += row["correct"]
            totals["cost"] += row.get("cost_usd") or 0
            flag = "ok  " if row["correct"] else ("ERR " if row["error"] else "miss")
            print(f"{flag} {row['condition']} {row['question_id']} #{row['repeat_no']}  "
                  f"answer {row['answer_key'][:40]:<40} tools {row.get('tool_calls', 0):>2}  "
                  f"${row.get('cost_usd') or 0:.4f}  {row['seconds']}s"
                  + (f"  {row['error'][:80]}" if row["error"] else ""))
    print(f"\n{totals['correct']}/{len(jobs)} correct; cost ${totals['cost']:.4f}; batch {batch}")


if __name__ == "__main__":
    main()
