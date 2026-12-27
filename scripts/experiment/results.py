"""The results table, lake_engineer.experiment.runs (Iceberg): one row per conversation."""
from lab import trino_cursor

TABLE = "lake_engineer.experiment.runs"
COLUMNS = [
    ("batch_id", "varchar"), ("started_at", "timestamp(6) with time zone"), ("model", "varchar"),
    ("model_label", "varchar"), ("provider", "varchar"), ("condition", "varchar"),
    ("question_set", "varchar"), ("question_id", "varchar"), ("question_kind", "varchar"),
    ("repeat_no", "integer"), ("layers_version", "varchar"), ("submitted", "boolean"),
    ("correct", "boolean"), ("answer_json", "varchar"), ("answer_key", "varchar"), ("gold_json", "varchar"),
    ("explanation", "varchar"), ("tool_calls", "integer"), ("sql_calls", "integer"),
    ("metric_calls", "integer"), ("sparql_calls", "integer"), ("tool_errors", "integer"),
    ("prompt_tokens", "bigint"), ("completion_tokens", "bigint"), ("cost_usd", "double"),
    ("seconds", "double"), ("error", "varchar"), ("transcript", "varchar"),
    ("served_by", "varchar"),   # the provider(s) OpenRouter routed to; `provider` is what was requested
    # Set by rescore.py: the verdict given when the run was made, and when it was rescored.
    ("correct_initial", "boolean"), ("rescored_at", "timestamp(6) with time zone"),
]


def ensure_table() -> None:
    """Create the table, or add columns introduced since it was created (Iceberg schema evolution)."""
    cur = trino_cursor("engineer")
    cols = ",\n  ".join(f"{name} {dtype}" for name, dtype in COLUMNS)
    cur.execute(f"CREATE TABLE IF NOT EXISTS {TABLE} (\n  {cols}\n)")
    cur.fetchall()
    for name, dtype in COLUMNS:
        cur.execute(f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS {name} {dtype}")
        cur.fetchall()


def insert(row: dict) -> None:
    cur = trino_cursor("engineer")
    names = [c for c, _ in COLUMNS]
    placeholders = ", ".join(
        "from_iso8601_timestamp(?)" if c == "started_at" else "?" for c in names)
    cur.execute(f"INSERT INTO {TABLE} ({', '.join(names)}) VALUES ({placeholders})",
                [row.get(c) for c in names])
    cur.fetchall()
