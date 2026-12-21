# Python tools container: DuckDB (Iceberg REST client), Trino client, Kaggle CLI, dbt-trino.
ARG PYTHON_TAG=3.12-slim-bookworm
FROM python:${PYTHON_TAG}

ARG DUCKDB_VERSION
ARG TRINO_PY_VERSION
ARG KAGGLE_VERSION
ARG DBT_CORE_VERSION
ARG DBT_TRINO_VERSION
ARG BCRYPT_VERSION
ARG CRYPTOGRAPHY_VERSION
RUN pip install --no-cache-dir --root-user-action=ignore \
      "duckdb==${DUCKDB_VERSION}" "trino==${TRINO_PY_VERSION}" "kaggle==${KAGGLE_VERSION}" \
      "dbt-core==${DBT_CORE_VERSION}" "dbt-trino==${DBT_TRINO_VERSION}" \
      "bcrypt==${BCRYPT_VERSION}" "cryptography==${CRYPTOGRAPHY_VERSION}" \
 && python -c "import duckdb; c = duckdb.connect(); [c.install_extension(e) for e in ('iceberg', 'httpfs')]"

WORKDIR /work
CMD ["sleep", "infinity"]
