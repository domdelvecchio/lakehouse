"""Sets up Superset on the metric tables, through its REST API. Safe to run again.

- Database: Trino over HTTPS as the `superset` user, catalog lake_bi (Polaris principal bi,
  which may read the metrics namespace only).
- One dataset per metric table (scripts/semantic/metric_tables.py). Each dataset gets saved
  metrics named, labelled and described as in MetricFlow (dbt/target/semantic_manifest.json).
  Additive metrics are SUM(column); ratios are SUM(numerator) / SUM(denominator), so they stay
  correct at any grouping.
- Charts and the dashboard "Olist sales (metrics layer)".

Run: just superset   (needs `just up-semantic` and `just semantic`)
"""
import json
import os
from urllib.parse import quote

from bi.superset_api import CHECKED_CHARTS, DASHBOARD_SLUG, Superset
from semantic.metric_tables import TABLES, column_name

DATABASE = "Lakehouse metrics (Trino lake_bi)"
MANIFEST = "/work/dbt/target/semantic_manifest.json"
DASHBOARD = "Olist sales (metrics layer)"


def mf_metrics() -> dict:
    with open(MANIFEST) as f:
        return {m["name"]: m for m in json.load(f)["metrics"]}


def database(api: Superset) -> int:
    password = quote(os.environ["TRINO_SUPERSET_PASSWORD"], safe="")
    body = {
        "database_name": DATABASE,
        "sqlalchemy_uri": f"trino://superset:{password}@trino:8443/lake_bi",
        "expose_in_sqllab": True,
        "extra": json.dumps({"engine_params": {"connect_args": {
            "http_scheme": "https", "verify": "/run/trino-auth/trino.crt"}}}),
    }
    found = api.find("database", "database_name", DATABASE)
    if found:
        api.call("PUT", f"database/{found['id']}", json=body)
        print(f"ok   database '{DATABASE}' updated")
        return found["id"]
    db_id = api.call("POST", "database/", json=body)["id"]
    print(f"ok   database '{DATABASE}' created")
    return db_id


def metric_sql(m: dict) -> str:
    if m["type"] == "ratio":
        num, den = m["type_params"]["numerator"]["name"], m["type_params"]["denominator"]["name"]
        return f"CAST(SUM({num}) AS DOUBLE) / NULLIF(SUM({den}), 0)"
    return f"SUM({m['name']})"


def dataset(api: Superset, db_id: int, table: str, metrics: dict) -> int:
    description, metric_names, _ = TABLES[table]
    found = api.find("dataset", "table_name", table)
    if found:
        ds_id = found["id"]
        api.call("PUT", f"dataset/{ds_id}/refresh")   # pick up column changes
    else:
        ds_id = api.call("POST", "dataset/", json={"database": db_id, "schema": "metrics",
                                                    "table_name": table})["id"]
    current = api.call("GET", f"dataset/{ds_id}")["result"]["metrics"]
    existing = {m["metric_name"]: m["id"] for m in current}
    expressions = {m["metric_name"]: m["expression"] for m in current}
    wanted = []
    for name in metric_names:
        m = metrics[name]
        item = {"metric_name": name, "expression": metric_sql(m), "verbose_name": m.get("label") or name,
                "description": " ".join((m.get("description") or "").split()),
                "d3format": ".1%" if name.endswith("_rate") else None}
        if name in existing:
            item["id"] = existing[name]
        wanted.append(item)
    wanted += [{"id": i, "metric_name": n, "expression": expressions[n]}   # e.g. Superset's default COUNT(*)
               for n, i in existing.items() if n not in metric_names]
    api.call("PUT", f"dataset/{ds_id}", json={"description": description, "metrics": wanted})
    print(f"ok   dataset metrics.{table} ({len(metric_names)} metrics)")
    return ds_id


def chart(api: Superset, name: str, ds_id: int, params: dict, queries: list | None = None) -> int:
    params = {"datasource": f"{ds_id}__table", **params}
    body = {"slice_name": name, "viz_type": params["viz_type"], "datasource_id": ds_id,
            "datasource_type": "table", "params": json.dumps(params)}
    if queries is not None:   # a saved query lets the chart data API (and the check) run it by id
        body["query_context"] = json.dumps({
            "datasource": {"id": ds_id, "type": "table"}, "force": False, "queries": queries,
            "form_data": params, "result_format": "json", "result_type": "full"})
    found = api.find("chart", "slice_name", name)
    if found:
        api.call("PUT", f"chart/{found['id']}", json=body)
        return found["id"]
    return api.call("POST", "chart/", json=body)["id"]


def dashboard(api: Superset, rows: list[list[tuple[int, str, int]]]) -> int:
    """rows: [[(chart_id, name, width of 12), ...], ...]"""
    layout = {
        "DASHBOARD_VERSION_KEY": "v2",
        "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
        "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
        "HEADER_ID": {"type": "HEADER", "id": "HEADER_ID", "meta": {"text": DASHBOARD}},
    }
    for r, row in enumerate(rows):
        row_id = f"ROW-{r}"
        layout["GRID_ID"]["children"].append(row_id)
        layout[row_id] = {"type": "ROW", "id": row_id, "children": [], "parents": ["ROOT_ID", "GRID_ID"],
                          "meta": {"background": "BACKGROUND_TRANSPARENT"}}
        for chart_id, name, width in row:
            cid = f"CHART-{chart_id}"
            layout[row_id]["children"].append(cid)
            layout[cid] = {"type": "CHART", "id": cid, "children": [],
                           "parents": ["ROOT_ID", "GRID_ID", row_id],
                           "meta": {"chartId": chart_id, "width": width, "height": 50, "sliceName": name}}
    body = {"dashboard_title": DASHBOARD, "slug": DASHBOARD_SLUG, "published": True,
            "position_json": json.dumps(layout)}
    found = api.find("dashboard", "slug", DASHBOARD_SLUG)
    dash_id = found["id"] if found else api.call("POST", "dashboard/", json=body)["id"]
    if found:
        api.call("PUT", f"dashboard/{dash_id}", json=body)
    for row in rows:
        for chart_id, _, _ in row:
            api.call("PUT", f"chart/{chart_id}", json={"dashboards": [dash_id]})
    return dash_id


def main() -> None:
    api = Superset()
    metrics = mf_metrics()
    db_id = database(api)
    ds = {t: dataset(api, db_id, t, metrics) for t in TABLES}

    big = []
    for name, metric in CHECKED_CHARTS.items():
        table = "customers_by_region" if metric == "repeat_customers" else "sales_monthly"
        params = {"viz_type": "big_number_total", "metric": metric, "y_axis_format": "SMART_NUMBER",
                  "subheader": " ".join(metrics[metric]["description"].split())[:120]}
        queries = [{"metrics": [metric], "columns": [], "filters": [], "row_limit": 1}]
        big.append((chart(api, name, ds[table], params, queries), name, 3))

    month = column_name("metric_time__month")
    trend = ("GMV by purchase month", chart(api, "GMV by purchase month", ds["sales_monthly"], {
        "viz_type": "echarts_timeseries_line", "x_axis": month, "time_grain_sqla": "P1M",
        "metrics": ["gmv", "gmv_plus_freight", "payments_delivered"], "groupby": [], "row_limit": 1000,
        "y_axis_format": "SMART_NUMBER", "show_legend": True}))
    late = ("Late delivery rate by customer region", chart(
        api, "Late delivery rate by customer region", ds["sales_by_customer_state"], {
            "viz_type": "echarts_timeseries_bar", "x_axis": "customer_region_name",
            "metrics": ["late_delivery_rate"], "groupby": [], "row_limit": 100, "y_axis_format": ".1%",
            "x_axis_sort": "late_delivery_rate", "x_axis_sort_asc": False}))
    repeat = ("Repeat customers by region", chart(api, "Repeat customers by region", ds["customers_by_region"], {
        "viz_type": "table", "query_mode": "aggregate", "groupby": ["customer_region_name"],
        "metrics": ["customers_with_sale", "repeat_customers", "repeat_customer_rate"],
        "order_desc": True, "timeseries_limit_metric": "repeat_customer_rate", "row_limit": 100}))
    category = ("GMV by product category (top 15)", chart(
        api, "GMV by product category (top 15)", ds["sales_by_category"], {
            "viz_type": "echarts_timeseries_bar", "x_axis": "product_category_name_en",
            "metrics": ["gmv"], "groupby": [], "row_limit": 15, "y_axis_format": "SMART_NUMBER",
            "x_axis_sort": "gmv", "x_axis_sort_asc": False}))
    print(f"ok   {len(big) + 4} charts")

    dash_id = dashboard(api, [big, [(trend[1], trend[0], 12)],
                              [(late[1], late[0], 6), (repeat[1], repeat[0], 6)],
                              [(category[1], category[0], 12)]])
    print(f"ok   dashboard '{DASHBOARD}' (id {dash_id}): http://localhost:8088/superset/dashboard/{DASHBOARD_SLUG}/")


if __name__ == "__main__":
    main()
