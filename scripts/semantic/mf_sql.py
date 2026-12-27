"""MetricFlow as a library: the SQL for a metric query, for Trino or Databricks, without a connection.

The `mf` CLI always reads dbt/target/semantic_manifest.json and connects through the dbt
profile. The metric tables and metric views only need MetricFlow's SQL, so this module loads
a semantic manifest (dbt/target for the local lab, dbt/target-databricks for Databricks) and
renders the query with that engine's SQL renderer. The definitions still come only from
dbt/models/semantic.
"""
from functools import lru_cache
from pathlib import Path

from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlEngine
from metricflow.sql.render.databricks import DatabricksSqlPlanRenderer
from metricflow.sql.render.trino import TrinoSqlPlanRenderer
from metricflow_semantics.model.dbt_manifest_parser import parse_manifest_from_dbt_generated_manifest
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

PLATFORMS = {
    # platform -> (semantic manifest, engine, renderer)
    "local": (Path("/work/dbt/target/semantic_manifest.json"), SqlEngine.TRINO, TrinoSqlPlanRenderer),
    "databricks": (Path("/work/dbt/target-databricks/semantic_manifest.json"), SqlEngine.DATABRICKS, DatabricksSqlPlanRenderer),
}


class _RenderOnlyClient:
    """Enough of MetricFlow's SqlClient to plan and render SQL; it never runs a query."""

    def __init__(self, engine: SqlEngine, renderer) -> None:
        self.sql_engine_type = engine
        self.sql_plan_renderer = renderer()

    def query(self, *_args, **_kwargs):
        raise RuntimeError("render-only client: run the SQL yourself")

    execute = dry_run = query

    def close(self) -> None:
        pass

    def render_bind_parameter_key(self, bind_parameter_key: str) -> str:
        return f":{bind_parameter_key}"


@lru_cache(maxsize=None)
def engine(platform: str) -> MetricFlowEngine:
    manifest_path, sql_engine, renderer = PLATFORMS[platform]
    if not manifest_path.exists():
        hint = "just dbt parse" if platform == "local" else "just dbt-databricks parse"
        raise SystemExit(f"{manifest_path} is missing: run `{hint}` first.")
    manifest = parse_manifest_from_dbt_generated_manifest(manifest_json_string=manifest_path.read_text())
    return MetricFlowEngine(semantic_manifest_lookup=SemanticManifestLookup(manifest),
                            sql_client=_RenderOnlyClient(sql_engine, renderer))


def query_sql(platform: str, metrics: list[str], group_by: list[str], where: list[str] | None = None) -> str:
    """The SQL MetricFlow runs for these metrics by these dimensions on the platform."""
    request = MetricFlowQueryRequest.create(metric_names=metrics, group_by_names=group_by,
                                            where_constraints=where or None)
    return engine(platform).explain(request).sql_statement.without_descriptions.sql
