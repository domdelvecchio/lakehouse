# Python tools container: DuckDB (Iceberg REST client), Trino client, Kaggle CLI, dbt-trino,
# MetricFlow (mf) and the Apache Ossie dbt converter (ossie-dbt).
ARG PYTHON_TAG=3.12-slim-bookworm
FROM python:${PYTHON_TAG}

ARG DUCKDB_VERSION
ARG TRINO_PY_VERSION
ARG KAGGLE_VERSION
ARG DBT_CORE_VERSION
ARG DBT_TRINO_VERSION
ARG BCRYPT_VERSION
ARG CRYPTOGRAPHY_VERSION
ARG DBT_METRICFLOW_VERSION
ARG OSSIE_COMMIT
ARG OSSIE_CONVERTERS_COMMIT
RUN pip install --no-cache-dir --root-user-action=ignore \
      "duckdb==${DUCKDB_VERSION}" "trino==${TRINO_PY_VERSION}" "kaggle==${KAGGLE_VERSION}" \
      "dbt-core==${DBT_CORE_VERSION}" "dbt-trino==${DBT_TRINO_VERSION}" \
      "dbt-metricflow[dbt-trino]==${DBT_METRICFLOW_VERSION}" \
      "bcrypt==${BCRYPT_VERSION}" "cryptography==${CRYPTOGRAPHY_VERSION}" \
      "apache-ossie @ https://github.com/apache/ossie/archive/${OSSIE_COMMIT}.tar.gz#subdirectory=python" \
      "apache-ossie-dbt @ https://github.com/apache/ossie-converters/archive/${OSSIE_CONVERTERS_COMMIT}.tar.gz#subdirectory=dbt" \
 && python -c "import duckdb; c = duckdb.connect(); [c.install_extension(e) for e in ('iceberg', 'httpfs')]"

WORKDIR /work
CMD ["sleep", "infinity"]
