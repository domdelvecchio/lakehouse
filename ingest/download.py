"""Downloads the Olist Brazilian e-commerce dataset from Kaggle into data/raw/olist.

The first download records each CSV's SHA-256 in ingest/olist_manifest.json (committed).
Later runs check the files against it, so everyone loads exactly the same data.
Skips the download when the files are already present and match.

Needs KAGGLE_API_TOKEN in the environment (from .env). Run: just download
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

DATASET = "olistbr/brazilian-ecommerce"
RAW = Path("/work/data/raw/olist")
MANIFEST = Path("/work/ingest/olist_manifest.json")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def current() -> dict:
    return {p.name: {"sha256": sha256(p), "bytes": p.stat().st_size} for p in sorted(RAW.glob("*.csv"))}


def matches(expected: dict) -> bool:
    return bool(expected) and current() == expected


expected = json.loads(MANIFEST.read_text())["files"] if MANIFEST.exists() else {}

if matches(expected):
    print(f"Olist already downloaded and verified ({len(expected)} files).")
    sys.exit(0)

RAW.mkdir(parents=True, exist_ok=True)
print(f"Downloading {DATASET} ...")
subprocess.run(
    ["kaggle", "datasets", "download", "-d", DATASET, "-p", str(RAW), "--unzip", "--force"],
    check=True,
)

files = current()
if expected:
    if files != expected:
        bad = sorted(set(files) ^ set(expected) | {k for k in files if files.get(k) != expected.get(k)})
        print(f"Checksum mismatch against {MANIFEST.name}: {bad}")
        sys.exit(1)
    print(f"Verified {len(files)} files against {MANIFEST.name}.")
else:
    MANIFEST.write_text(json.dumps({"dataset": DATASET, "files": files}, indent=2) + "\n")
    print(f"Recorded {len(files)} files in {MANIFEST.name}.")

for name, meta in files.items():
    print(f"  {meta['bytes']:>12,}  {name}")
