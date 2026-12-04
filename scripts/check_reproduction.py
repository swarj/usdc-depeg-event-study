#!/usr/bin/env python
"""Compare results/summary.json with the numbers recorded in the original notebook's saved outputs.

Run after scripts/run_analysis.py on the REAL data. A mismatch means the data files or code differ from the
notebook run (or that the notebook outputs were stale); investigate before quoting any number.
    python scripts/check_reproduction.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def lookup(obj, path: str):
    for key in path.split("."):
        obj = obj[int(key)] if isinstance(obj, list) else obj[key]
    return obj


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", type=Path, default=ROOT / "results" / "summary.json")
    ap.add_argument("--reference", type=Path, default=ROOT / "reference" / "notebook_reference_values.json")
    a = ap.parse_args()

    summary = json.loads(a.summary.read_text())
    checks = json.loads(a.reference.read_text())["checks"]
    failed = 0
    for c in checks:
        try:
            got = lookup(summary, c["path"])
        except (KeyError, IndexError, TypeError):
            got = None
        exp, tol = c["expected"], c.get("tol")
        ok = (got == exp) if tol is None else (got is not None and abs(got - exp) <= tol)
        failed += not ok
        print(f"{'OK  ' if ok else 'FAIL'} {c['path']:60s} expected {exp!r} (tol {tol}) got {got!r}")
    print(f"\n{len(checks) - failed}/{len(checks)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
