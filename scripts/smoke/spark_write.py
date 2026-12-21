"""Phase 1 smoke test, step 1: Spark writes an Iceberg table through Polaris.

Usage: spark-submit scripts/smoke/spark_write.py <run_id>
"""
import sys

from pyspark.sql import SparkSession

run_id = sys.argv[1]
spark = SparkSession.builder.appName("smoke-write").getOrCreate()

spark.sql("""
    CREATE TABLE IF NOT EXISTS bronze.smoke (
        id BIGINT, label STRING, run_id STRING, written_at TIMESTAMP
    ) USING iceberg
""")

rows = [(i, f"row-{i}", run_id) for i in range(1, 101)]
df = spark.createDataFrame(rows, "id BIGINT, label STRING, run_id STRING")
df.createOrReplaceTempView("new_rows")
spark.sql("""
    INSERT OVERWRITE bronze.smoke
    SELECT id, label, run_id, current_timestamp() FROM new_rows
""")

count = spark.table("bronze.smoke").where(f"run_id = '{run_id}'").count()
print(f"[spark] wrote bronze.smoke: {count} rows, run_id={run_id}")
spark.stop()
