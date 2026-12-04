#!/usr/bin/env python
"""Robustness of the findings to the dust filter (MIN_NOTIONAL): re-run the analysis at several thresholds.

    python scripts/sensitivity.py                   # 10, 100 and 1,000 USDC
    python scripts/sensitivity.py --thresholds 10 50 100 500 1000

Writes results/tables/sensitivity_min_notional.csv (and a full run per threshold under results/sensitivity/).
Read the table across each row: if the trough, exit times and half-life barely move, the filter is not
driving the findings.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd  # noqa: E402

from depeg import config as C  # noqa: E402
from depeg.analysis import sensitivity_table  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=C.DATA_DIR)
    ap.add_argument("--results-dir", type=Path, default=C.RESULTS_DIR)
    ap.add_argument("--thresholds", type=float, nargs="+", default=[10, 100, 1000])
    a = ap.parse_args()
    table = sensitivity_table(a.data_dir, a.results_dir, [int(t) if float(t).is_integer() else t for t in a.thresholds])
    with pd.option_context("display.max_columns", None, "display.width", 200):
        print(table.T)
    print(f"\nSaved to {a.results_dir / 'tables' / 'sensitivity_min_notional.csv'}")


if __name__ == "__main__":
    main()
