#!/usr/bin/env python
"""Run the full analysis from the cached data files and write tables, figures and results/summary.json.

    python scripts/run_analysis.py
    python scripts/run_analysis.py --data-dir /path/to/data --results-dir /path/to/results
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from depeg import config as C  # noqa: E402
from depeg.analysis import run_analysis  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=C.DATA_DIR)
    ap.add_argument("--results-dir", type=Path, default=C.RESULTS_DIR)
    ap.add_argument("--no-figures", action="store_true")
    a = ap.parse_args()

    s = run_analysis(a.data_dir, a.results_dir, make_figures=not a.no_figures)

    print("\n=== key numbers (full detail in results/summary.json) ===")
    print(f"swaps kept after dust filter : {s['swaps']['kept']:,} of {s['swaps']['total']:,}")
    print(f"hourly rows (implied series) : {s['hourly_rows']}")
    b = s["baseline"]
    print(f"baseline ({b['hours']} h)      : std {b['std']:.1f} bps, 99th pct |dev| {b['p99_abs']:.1f} bps")
    for name, p in s["peaks"].items():
        print(f"peak  {name:22s}: {p['peak_bps']:>6} bps at {p['peak_time']}")
    for name, e in s["exits"].items():
        print(f"exits {name:22s}: " + " | ".join(f"{k.replace('stays above ', '>')}: {v}" for k, v in e.items()))
    for name, h in s["half_life"].items():
        print(f"half-life {name:20s}: {h['half_life_hours']} h (95% CI {h['ci95_hours']}, n={h['n_hours']})")
    t = s["last_price_ties"]
    print(f"last-swap ties               : {t['hours_with_tied_last_swap']} hours have several swaps at the final timestamp; "
          f"trough hour: {t['trough_hour_n_at_last_ts']} swaps, price range {t['trough_hour_price_range_bps']:.1f} bps "
          f"(ordering: {t['ordering_column_used'] or 'file order'})")
    print(f"hourly corr of changes       : {s['hourly_corr_changes']:.2f}")
    print(f"minute-level gap std         : {s['minute_gap']['std']:.1f} bps")
    print(f"\nTables  -> {a.results_dir / 'tables'}\nFigures -> {a.results_dir / 'figures'}")


if __name__ == "__main__":
    main()
