"""Loads the Olist CSVs into bronze Iceberg tables through Polaris, as-is.

Bronze keeps every column as text, exactly as in the file; typing happens in silver.
Two columns are added: _source_file and _ingested_at. Each table is replaced on every run.

Every file is also counted with Python's csv module, and the load fails if Spark's
row count differs: the reviews file has line breaks inside quoted comments, and a
wrong parser setting would silently split or merge rows.

Run: just load
"""
import csv
import sys
from pathlib import Path

from olist_tables import TABLES  # CSV file -> bronze table
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

RAW = Path("/work/data/raw/olist")


def csv_record_count(path: Path) -> int:
    with path.open(newline="", encoding="utf-8-sig") as f:
        return sum(1 for _ in csv.reader(f)) - 1  # minus header


spark = SparkSession.builder.appName("load-bronze").getOrCreate()
spark.sql("CREATE NAMESPACE IF NOT EXISTS bronze")

failed = []
for file_name, table in TABLES.items():
    path = RAW / file_name
    df = (
        spark.read.option("header", True)
        .option("multiLine", True)
        .option("quote", '"')
        .option("escape", '"')
        .option("encoding", "UTF-8")
        .option("inferSchema", False)
        .csv(str(path))
    )
    # Strip a UTF-8 byte-order mark from the first header, if Spark kept it.
    df = df.toDF(*[c.lstrip("\ufeff") for c in df.columns])
    df = df.withColumn("_source_file", F.lit(file_name)).withColumn("_ingested_at", F.current_timestamp())

    df.writeTo(f"bronze.{table}").using("iceberg").createOrReplace()

    loaded = spark.table(f"bronze.{table}").count()
    expected = csv_record_count(path)
    status = "ok  " if loaded == expected else "FAIL"
    if loaded != expected:
        failed.append(table)
    print(f"[bronze] {status} {table:<36} {loaded:>9,} rows (csv module: {expected:,})")

spark.stop()
if failed:
    print(f"Row count mismatch: {failed}")
    sys.exit(1)
print(f"Loaded {len(TABLES)} bronze tables.")
