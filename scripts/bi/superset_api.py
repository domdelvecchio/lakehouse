"""Small client for Superset's REST API (login, CSRF, find-or-create), and the chart totals
read by the metrics check.

Superset runs at http://superset:8088 in the semantic profile (`just up-semantic`).
"""
import os

import requests

SUPERSET = os.environ.get("SUPERSET_URL", "http://superset:8088")
DASHBOARD_SLUG = "olist-sales"
# Big-number charts the metrics check reads back: chart name -> saved metric.
CHECKED_CHARTS = {
    "GMV (revenue)": "gmv",
    "Sales (delivered orders)": "delivered_orders",
    "Late deliveries": "late_deliveries",
    "Repeat customers": "repeat_customers",
}


class Superset:
    def __init__(self):
        self.s = requests.Session()
        try:
            r = self.s.post(f"{SUPERSET}/api/v1/security/login", timeout=10, json={
                "username": "admin", "password": os.environ["SUPERSET_ADMIN_PASSWORD"],
                "provider": "db", "refresh": True})
        except requests.ConnectionError as exc:
            raise ConnectionError(f"Superset not reachable at {SUPERSET}; run `just up-semantic`") from exc
        r.raise_for_status()
        self.s.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        csrf = self.s.get(f"{SUPERSET}/api/v1/security/csrf_token/", timeout=10)
        csrf.raise_for_status()
        self.s.headers.update({"X-CSRFToken": csrf.json()["result"], "Referer": SUPERSET})

    def call(self, method: str, path: str, **kwargs) -> dict:
        r = self.s.request(method, f"{SUPERSET}/api/v1/{path}", timeout=120, **kwargs)
        if not r.ok:
            raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:1000]}")
        return r.json() if r.content else {}

    def find(self, resource: str, column: str, value: str) -> dict | None:
        """First object of `resource` whose `column` equals `value` (rison filter)."""
        q = f"(filters:!((col:{column},opr:eq,value:'{value}')),page_size:100)"
        rows = self.call("GET", f"{resource}/", params={"q": q})["result"]
        return rows[0] if rows else None


def chart_totals() -> dict[str, float]:
    """Saved metric -> value, from each checked chart's data endpoint (its saved query)."""
    api = Superset()
    totals = {}
    for name, metric in CHECKED_CHARTS.items():
        chart = api.find("chart", "slice_name", name)
        if chart is None:
            raise RuntimeError(f"Chart '{name}' not found; run `just superset`")
        result = api.call("GET", f"chart/{chart['id']}/data/", params={"format": "json"})
        totals[metric] = result["result"][0]["data"][0][metric]
    return totals
