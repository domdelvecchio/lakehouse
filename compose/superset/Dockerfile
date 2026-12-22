# Superset with the Trino driver (the official image ships without database drivers).
ARG SUPERSET_TAG
FROM apache/superset:${SUPERSET_TAG}

ARG TRINO_PY_VERSION
USER root
RUN uv pip install --no-cache --python /app/.venv/bin/python "trino==${TRINO_PY_VERSION}"
USER superset
