"""Captures the report's screenshots of OpenMetadata and Superset (just report-screenshots).

Runs in the `screenshots` container (headless Chromium, Playwright) on the stack's network,
logs in to each tool as its admin, and writes PNGs to docs/report/img/. Needs the governance
and semantic profiles running, with `just catalog` and `just superset` done.

Usage: python screenshots.py [name ...]   (default: every shot)
"""
import os
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

OUT = Path("/work/img")
OM = "http://openmetadata:8585"
SS = "http://superset:8088"
FQN = "lakehouse_trino.lake_engineer"
VIEW = {"width": 1600, "height": 1000}

ONTOP = "http://ontop:8080"
# Typed into Ontop's query page before its screenshot: the ontology's definitions at work
# (RepeatCustomer from the mapping, regions from the SKOS geography scheme).
SPARQL = """PREFIX : <https://lakehouse.lab/olist/ontology#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>

# Repeat customers (people with more than one sale) per region
SELECT ?region (COUNT(DISTINCT ?customer) AS ?repeat_customers) WHERE {
  ?customer a :RepeatCustomer ; :locatedIn ?state .
  ?state skos:broader ?r .
  ?r skos:prefLabel ?region . FILTER(lang(?region) = "en")
}
GROUP BY ?region
ORDER BY DESC(?repeat_customers)"""


def run_sparql(page: Page) -> None:
    page.evaluate("q => document.querySelector('.CodeMirror').CodeMirror.setValue(q)", SPARQL)
    page.locator(".yasqe_queryButton, button[title*='query' i]").first.click()
    page.wait_for_selector(".yasr table td, .dataTable td", timeout=30_000)

# name -> (tool, path, seconds to settle, full page, crop height or None)
SHOTS = {
    "om-gold-schema": ("om", f"/databaseSchema/{FQN}.gold", 4, False, None),
    "om-fct-orders": ("om", f"/table/{FQN}.gold.fct_orders", 4, False, None),
    "om-lineage": ("om", f"/table/{FQN}.gold.fct_orders/lineage", 8, False, None),
    "om-lineage-raw": ("om", f"/table/{FQN}.bronze.orders/lineage", 8, False, None),
    "om-metrics-schema": ("om", f"/databaseSchema/{FQN}.metrics", 4, False, None),
    "superset-dashboard": ("ss", "/superset/dashboard/olist-sales/", 15, True, None),
    "superset-datasets": ("ss", "/tablemodelview/list/", 4, False, 640),
    "ontop-portal": ("ontop", "/", 2, False, 720),
}
ACTIONS = {"ontop-portal": run_sparql}   # run after the page settles, before the screenshot


def login_om(page: Page) -> None:
    page.goto(f"{OM}/signin")
    page.locator("input#email, input[name=email], input[type=email]").first.fill("admin@open-metadata.org")
    page.locator("input#password, input[name=password], input[type=password]").first.fill(
        os.environ["OM_ADMIN_PASSWORD"])
    page.locator("button[type=submit]").first.click()
    page.wait_for_url(lambda url: "/signin" not in url, timeout=30_000)


def login_superset(page: Page) -> None:
    page.goto(f"{SS}/login/")
    page.fill("input[name=username], input#username", "admin")
    page.fill("input[name=password], input#password", os.environ["SUPERSET_ADMIN_PASSWORD"])
    page.locator("button[type=submit], input[type=submit]").first.click()
    page.wait_for_url(lambda url: "/login" not in url, timeout=30_000)


def main() -> None:
    wanted = sys.argv[1:] or list(SHOTS)
    unknown = [w for w in wanted if w not in SHOTS]
    if unknown:
        sys.exit(f"Unknown shots {unknown}; known: {list(SHOTS)}")
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        pages = {}
        for tool, login, base in (("om", login_om, OM), ("ss", login_superset, SS), ("ontop", None, ONTOP)):
            if any(SHOTS[w][0] == tool for w in wanted):
                page = browser.new_context(viewport=VIEW).new_page()
                if login:
                    login(page)
                pages[tool] = (page, base)
        for name in wanted:
            tool, path, settle, full, height = SHOTS[name]
            page, base = pages[tool]
            page.goto(base + path)
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(settle * 1000)
            if name in ACTIONS:
                ACTIONS[name](page)
                page.wait_for_timeout(1000)
            clip = {"x": 0, "y": 0, "width": VIEW["width"], "height": height} if height else None
            page.screenshot(path=OUT / f"{name}.png", full_page=full, clip=clip)
            print(f"ok   {name}.png")
        browser.close()


if __name__ == "__main__":
    main()
