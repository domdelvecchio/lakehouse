# OpenMetadata ingestion without Airflow: the `metadata` CLI with the Trino and dbt connectors.
# Run on demand by `just catalog`.
ARG OM_PYTHON_TAG=3.11-slim-bookworm
FROM python:${OM_PYTHON_TAG}

ARG OPENMETADATA_INGESTION_VERSION
RUN pip install --no-cache-dir --root-user-action=ignore \
      "openmetadata-ingestion[trino,dbt]==${OPENMETADATA_INGESTION_VERSION}"

WORKDIR /work
