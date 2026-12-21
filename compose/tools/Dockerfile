# Python tools container: DuckDB (Iceberg REST client) and the Trino client.
ARG PYTHON_TAG
FROM python:${PYTHON_TAG}

ARG DUCKDB_VERSION
ARG TRINO_PY_VERSION
RUN pip install --no-cache-dir "duckdb==${DUCKDB_VERSION}" "trino==${TRINO_PY_VERSION}" \
 && python -c "import duckdb; c = duckdb.connect(); [c.install_extension(e) for e in ('iceberg', 'httpfs')]"

WORKDIR /work
CMD ["sleep", "infinity"]
