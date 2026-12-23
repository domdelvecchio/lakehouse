"""Tests the ontology files without the stack: every Turtle file parses, and the SHACL shapes
accept ontology/shapes/tests/valid.ttl and report each fault in invalid.ttl.

Fast (about a second), so the Git pre-commit hook runs it (just hooks).
Run: python scripts/ontology/shapes_test.py [ontology dir]   (tools container: just shapes-test)
"""
import re
import sys
from collections import Counter
from pathlib import Path

from pyshacl import validate
from rdflib import Graph, Namespace
from rdflib.namespace import RDF

SH = Namespace("http://www.w3.org/ns/shacl#")
ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else "/work/ontology")


def shapes_reporting(data: Graph, shapes: Graph) -> Counter:
    _, rep, _ = validate(data, shacl_graph=shapes, inference="none", allow_warnings=False)
    found = Counter()
    for result in rep.subjects(RDF.type, SH.ValidationResult):
        shape = rep.value(result, SH.sourceShape)
        for parent in shapes.subjects(SH.property, shape):
            shape = parent
        found[str(shape).rsplit("#", 1)[-1]] += 1
    return found


def main() -> int:
    failures = 0
    files = sorted(p for p in ROOT.rglob("*.ttl") if "build" not in p.parts)
    for path in files:
        try:
            Graph().parse(path, format="turtle")
        except Exception as exc:  # noqa: BLE001 - report every bad file
            print(f"FAIL {path.relative_to(ROOT)} does not parse: {exc}")
            failures += 1
    print(f"ok   {len(files) - failures}/{len(files)} Turtle files parse")

    shapes = Graph().parse(ROOT / "shapes/olist-shapes.ttl")
    tests = ROOT / "shapes/tests"
    valid = Graph().parse(tests / "valid.ttl")
    found = shapes_reporting(valid, shapes)
    print(f"{'ok  ' if not found else 'FAIL'} valid.ttl conforms" + (f": {dict(found)}" if found else ""))
    failures += bool(found)

    invalid_text = (tests / "invalid.ttl").read_text(encoding="utf-8")
    expected = set(re.findall(r"^# expect: (\w+)", invalid_text, re.M))
    found = shapes_reporting(valid + Graph().parse(data=invalid_text, format="turtle"), shapes)
    missing, extra = expected - set(found), set(found) - expected
    ok = not missing and not extra
    print(f"{'ok  ' if ok else 'FAIL'} invalid.ttl: {len(expected & set(found))}/{len(expected)} faults reported"
          + (f"; not reported: {sorted(missing)}" if missing else "")
          + (f"; unexpected: {sorted(extra)}" if extra else ""))
    failures += not ok
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
