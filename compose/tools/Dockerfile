# Python tools container: DuckDB (Iceberg REST client), Trino client, Kaggle CLI, dbt-trino,
# MetricFlow (mf), the Apache Ossie dbt converter (ossie-dbt), rdflib, pySHACL and the OpenAI
# client (for OpenRouter, AI experiment); dbt-databricks, the Databricks SQL connector, SDK and
# CLI (phase 7).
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
ARG PYSHACL_VERSION
ARG RDFLIB_VERSION
ARG OPENAI_PY_VERSION
ARG DBT_DATABRICKS_VERSION
ARG DATABRICKS_SQL_VERSION
ARG DATABRICKS_SDK_VERSION
ARG DATABRICKS_CLI_VERSION
# Databricks (phase 7): dbt adapter, SQL connector, SDK, and the CLI (a Go binary from GitHub).
RUN pip install --no-cache-dir --root-user-action=ignore \
      "dbt-core==${DBT_CORE_VERSION}" "dbt-databricks==${DBT_DATABRICKS_VERSION}" \
      "databricks-sql-connector==${DATABRICKS_SQL_VERSION}" "databricks-sdk==${DATABRICKS_SDK_VERSION}" \
 && python -c "import io, os, urllib.request, zipfile; \
url = 'https://github.com/databricks/cli/releases/download/v${DATABRICKS_CLI_VERSION}/databricks_cli_${DATABRICKS_CLI_VERSION}_linux_amd64.zip'; \
zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(url).read())).extract('databricks', '/usr/local/bin'); \
os.chmod('/usr/local/bin/databricks', 0o755)" \
 && databricks --version
RUN pip install --no-cache-dir --root-user-action=ignore \
      "duckdb==${DUCKDB_VERSION}" "trino==${TRINO_PY_VERSION}" "kaggle==${KAGGLE_VERSION}" \
      "dbt-core==${DBT_CORE_VERSION}" "dbt-trino==${DBT_TRINO_VERSION}" \
      "dbt-metricflow[dbt-trino]==${DBT_METRICFLOW_VERSION}" \
      "bcrypt==${BCRYPT_VERSION}" "cryptography==${CRYPTOGRAPHY_VERSION}" \
      "pyshacl==${PYSHACL_VERSION}" "rdflib==${RDFLIB_VERSION}" "openai==${OPENAI_PY_VERSION}" \
      "apache-ossie @ https://github.com/apache/ossie/archive/${OSSIE_COMMIT}.tar.gz#subdirectory=python" \
      "apache-ossie-dbt @ https://github.com/apache/ossie-converters/archive/${OSSIE_CONVERTERS_COMMIT}.tar.gz#subdirectory=dbt" \
 && python -c "import duckdb; c = duckdb.connect(); [c.install_extension(e) for e in ('iceberg', 'httpfs')]"

WORKDIR /work
CMD ["sleep", "infinity"]
