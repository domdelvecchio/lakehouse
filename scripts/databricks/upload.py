"""Phase 7: upload the Olist CSVs to a Unity Catalog volume (just databricks-upload).

Creates the `lakehouse` catalog, the schemas the port uses (raw, bronze, silver, gold, semantic,
metrics) and the volume lakehouse.raw.olist, then uploads the nine files that `just download`
verified. A file whose size on the volume already matches the checksum manifest is skipped.
"""
import json
from pathlib import Path

from databricks.sdk.errors import NotFound
from workspace import CATALOG, Warehouse, client

RAW = Path("/work/data/raw/olist")
MANIFEST = json.loads(Path("/work/ingest/olist_manifest.json").read_text())["files"]
SCHEMAS = ["raw", "bronze", "silver", "gold", "semantic", "metrics"]
VOLUME = f"/Volumes/{CATALOG}/raw/olist"


def main() -> None:
    w = client()
    wh = Warehouse(w)
    wh.run(f"create catalog if not exists {CATALOG} comment 'Olist lakehouse, ported from the local lab (phase 7)'")
    for schema in SCHEMAS:
        wh.run(f"create schema if not exists {CATALOG}.{schema}")
    wh.run(f"create volume if not exists {CATALOG}.raw.olist comment 'The Olist CSVs as downloaded from Kaggle'")
    wh.close()
    print(f"Catalog {CATALOG}, schemas {', '.join(SCHEMAS)}, volume {VOLUME}")

    for name, meta in MANIFEST.items():
        local, remote = RAW / name, f"{VOLUME}/{name}"
        if not local.exists():
            raise SystemExit(f"{local} is missing: run `just download` first.")
        if local.stat().st_size != meta["bytes"]:
            raise SystemExit(f"{name}: size differs from the checksum manifest; run `just download` again.")
        try:
            if w.files.get_metadata(remote).content_length == meta["bytes"]:
                print(f"skip {name:<42} {meta['bytes']:>12,} bytes (already on the volume)")
                continue
        except NotFound:
            pass
        with local.open("rb") as f:
            w.files.upload(remote, f, overwrite=True)
        size = w.files.get_metadata(remote).content_length
        if size != meta["bytes"]:
            raise SystemExit(f"{name}: uploaded {size} bytes, expected {meta['bytes']}")
        print(f"ok   {name:<42} {size:>12,} bytes")
    print(f"{len(MANIFEST)} files on {VOLUME}")


if __name__ == "__main__":
    main()
