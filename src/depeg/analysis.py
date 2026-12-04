"""End-to-end analysis: cached data files in, tables / figures / summary.json out.

Mirrors the sections of the notebook (hourly comparison, disagreement diagnostics, recovery measures).
Inputs (see data/README.md):
    data/processed/swaps_decoded.parquet      decoded Uniswap swaps (both pools)
    data/raw/coinbase/ETH-USD_3600s.parquet   hourly ETH-USD candles, Feb 9 - Apr 9
    data/raw/coinbase/ETH-USD_60s.parquet     1-minute ETH-USD candles, Mar 10-13
    data/raw/kraken/USDCUSD_*.parquet         Kraken USDC-USD trades, Mar 9-13
    data/raw/kraken/ETHUSD_*.parquet          (optional) Kraken ETH-USD trades, Mar 10-13
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from .coinbase import drop_zero_volume
from .compare import (eth_leg_test, gap_diagnostics, hourly_overlay, hourly_vwap_comparison, minute_gap,
                      persistence, spread_proxy, window_sweep, worst_hours_minute_summary)
from .decode import dust_counts, prepare_pool_swaps
from .kraken import load_trades
from .measures import (ar1_half_life, baseline_stats, exit_table, final_exit, first_sustained, peak_table)
from .plots import plot_overlay, plot_recovery
from .series import implied_hourly, kraken_hourly, last_price_ties, minute_series, pool_hourly


# --------------------------------------------------------------------------- helpers
def _read_candles(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path)
    df.index = pd.to_datetime(df.index, utc=True)
    return df.sort_index()


def _clean(obj):
    """Make a nested structure JSON-safe (timestamps -> ISO strings, NaN/NaT -> None, numpy -> Python)."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, pd.Series):
        return _clean(obj.to_dict())
    if obj is pd.NaT or obj is None:
        return None
    if isinstance(obj, pd.Timestamp):
        return obj.isoformat()
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        return None if math.isnan(obj) else float(obj)
    return obj


def _desc(s: pd.Series) -> dict:
    return s.describe().to_dict()



def _check_inputs(data_dir: Path) -> None:
    """Fail early, with the commands needed, if cached input files are missing."""
    missing = []
    if not (C.processed_dir(data_dir) / C.DECODED_SWAPS_FILE).exists():
        missing.append(("decoded Uniswap swaps", "python scripts/fetch_data.py --source decode  "
                        "(or --source bigquery first if data/raw/swaps_raw.parquet is also missing)"))
    if not (C.coinbase_path(data_dir, 3600).exists() and C.coinbase_path(data_dir, 60).exists()):
        missing.append(("Coinbase ETH-USD candles", "python scripts/fetch_data.py --source coinbase  (a few minutes)"))
    kdir = C.kraken_dir(data_dir)
    if not (kdir.exists() and any(kdir.glob("USDCUSD_*.parquet"))):
        missing.append(("Kraken USDC-USD trades", "python scripts/fetch_data.py --source kraken  (slow: rate-limited)"))
    if missing:
        lines = "\n".join(f"  - {what}: {cmd}" for what, cmd in missing)
        raise SystemExit("Missing input data (see data/README.md):\n" + lines)

# --------------------------------------------------------------------------- main entry point
def run_analysis(data_dir: Path = C.DATA_DIR, results_dir: Path = C.RESULTS_DIR, make_figures: bool = True,
                 min_notional: float | None = None) -> dict:
    """Run the full analysis and return (and save) the summary of key numbers.

    min_notional overrides config.MIN_NOTIONAL (the dust filter, in USDC) for this run only.
    """
    min_notional = C.MIN_NOTIONAL if min_notional is None else min_notional
    data_dir, results_dir = Path(data_dir), Path(results_dir)
    tables, figures = results_dir / "tables", results_dir / "figures"
    tables.mkdir(parents=True, exist_ok=True)
    figures.mkdir(parents=True, exist_ok=True)

    _check_inputs(data_dir)

    # ---- 1. load cached inputs
    decoded = pd.read_parquet(C.processed_dir(data_dir) / C.DECODED_SWAPS_FILE)
    decoded["time"] = pd.to_datetime(decoded["time"], utc=True)
    eth_1h = _read_candles(C.coinbase_path(data_dir, 3600))
    eth_1m = drop_zero_volume(_read_candles(C.coinbase_path(data_dir, 60)))
    kr_trades = load_trades(C.kraken_dir(data_dir), "USDCUSD")

    # ---- 2. Uniswap swaps -> clean table, hourly implied USDC price
    clean_t = prepare_pool_swaps(decoded, C.WETH_POOL, min_notional)
    dust = dust_counts(decoded, C.WETH_POOL, min_notional)
    pool = pool_hourly(clean_t)
    m = implied_hourly(pool, eth_1h)
    zero_hours = eth_1h.index[eth_1h["volume"] == 0]

    # ---- 3. Kraken hourly bars and the hourly comparison
    hourly = kraken_hourly(kr_trades)
    w, kr, both, gap = hourly_overlay(m, hourly, *C.EVENT_SLICE)
    cmp_, gap_vwap = hourly_vwap_comparison(eth_1m, m, hourly, *C.EVENT_SLICE)

    series = {
        "implied (last price)": w["implied_bps"],
        "implied (VWAP)": cmp_["implied_vwap"],
        "kraken (last price)": kr,
        "kraken (VWAP)": cmp_["kraken_vwap"],
    }

    # ---- 4. recovery measures
    s_imp_full = m["implied_bps"]
    base = baseline_stats(s_imp_full, *C.BASELINE_SLICE)
    base_thr = round(base["p99_abs"])
    peaks = peak_table(series, C.ONSET_BPS)
    exits = exit_table(series, C.THRESHOLDS)
    ext = s_imp_full.loc[C.EXTENDED_SLICE[0]:C.EXTENDED_SLICE[1]]
    sustained = {k: first_sustained(ext, base_thr, k) for k in C.SUSTAINED_HOURS}
    half_life = {}
    for name in ["implied (last price)", "kraken (last price)"]:
        s = series[name]
        end = final_exit(s, C.AR1_EXIT_BPS)
        half_life[name] = ar1_half_life(s, s.idxmin(), end if pd.notna(end) else s.index[-1])

    # ---- 5. why do the two measures disagree? (hourly diagnostics, minute level, windows, persistence)
    diag = gap_diagnostics(both, gap, hourly, clean_t, m, kr_trades, eth_1m)
    pool_1m, imp_1m, kr_1m = minute_series(clean_t, eth_1m, kr_trades)
    grid, imp_g, kr_g, gap_1m = minute_gap(imp_1m, kr_1m, C.EVENT_START, C.EVENT_END, C.MAX_STALE)
    worst = worst_hours_minute_summary(gap, gap_1m)
    sweep = window_sweep(eth_1m, clean_t, kr_trades, C.WINDOW_FREQS, *C.MINUTE_SLICE)
    spread = spread_proxy(kr_trades, *C.EVENT_SLICE)
    acf, stress_tbl = persistence(gap_1m, kr_g, grid, C.AUTOCORR_LAGS, C.STRESS_BPS)

    eth_leg = None
    try:
        eth_k = load_trades(C.kraken_dir(data_dir), "ETHUSD")
        eth_leg = eth_leg_test(eth_k, pool_1m, imp_1m, kr_1m)
    except FileNotFoundError:
        print("Kraken ETHUSD trades not found: skipping the ETH-leg test.")

    ties = last_price_ties(clean_t)
    trough_hour = w["implied_bps"].idxmin()
    tie_summary = {
        "ordering_column_used": "log_index" if "log_index" in clean_t.columns else None,
        "hours_with_tied_last_swap": int((ties["n_at_last_ts"] > 1).sum()),
        "max_price_range_bps": float(ties["price_range_bps"].max()),
        "trough_hour_n_at_last_ts": int(ties["n_at_last_ts"].get(trough_hour, 0)),
        "trough_hour_price_range_bps": float(ties["price_range_bps"].get(trough_hour, float("nan"))),
    }

    # ---- 6. save tables and figures
    m.to_csv(tables / "hourly_implied.csv")
    hourly.to_csv(tables / "kraken_hourly.csv")
    both.assign(gap=gap).to_csv(tables / "hourly_comparison.csv")
    peaks.to_csv(tables / "peak_table.csv")
    exits.to_csv(tables / "exit_table.csv")
    diag.head(20).to_csv(tables / "gap_diagnostics_top20.csv")
    worst.to_csv(tables / "worst_hours_minute_summary.csv", index=False)
    sweep.to_csv(tables / "window_sweep.csv", index=False)
    stress_tbl.to_csv(tables / "stress_split.csv")
    if make_figures:
        t0 = w["implied_bps"].idxmin()
        plot_overlay(w, kr, figures / "overlay_implied_vs_kraken.png")
        plot_recovery(s_imp_full, series, base_thr, t0, t0, figures / "recovery_path.png")

    # ---- 7. summary of key numbers (the README and findings should quote these)
    summary = {
        "min_notional": min_notional,
        "swaps": dust,
        "hourly_rows": len(m),
        "last_price_ties": tie_summary,
        "zero_volume_coinbase_hours": [str(t) for t in zero_hours],
        "baseline": base,
        "baseline_threshold_bps": base_thr,
        "peak_over_baseline_std": abs(w["implied_bps"].min()) / base["std"],
        "peaks": peaks.to_dict(orient="index"),
        "exits": {col: exits[col].to_dict() for col in exits.columns},
        "first_sustained_inside_baseline_band": sustained,
        "half_life": half_life,
        "hourly_gap": _desc(gap),
        "hourly_corr_levels": both.corr().iloc[0, 1],
        "hourly_corr_changes": both.diff().corr().iloc[0, 1],
        "hourly_vwap_gap": _desc(gap_vwap),
        "hourly_vwap_corr_changes": cmp_.diff().corr().iloc[0, 1],
        "minute_gap": {**_desc(gap_1m), "share_over_100bps": float((gap_1m.abs() > 100).mean())},
        "window_sweep": sweep.round(2).to_dict(orient="records"),
        "kraken_spread_proxy": _desc(spread),
        "autocorr": acf,
        "stress_split": stress_tbl.reset_index().to_dict(orient="records"),
        # eth_leg_test already returns describe() tables, so they are converted, not described again
        "eth_leg": None if eth_leg is None else {k: v.to_dict() for k, v in eth_leg.items()},
    }
    summary = _clean(summary)
    (results_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary


# --------------------------------------------------------------------------- sensitivity to the dust filter
def sensitivity_table(data_dir: Path = C.DATA_DIR, results_dir: Path = C.RESULTS_DIR,
                      thresholds=(10, 100, 1000)) -> pd.DataFrame:
    """Re-run the analysis for several dust-filter thresholds and tabulate the headline numbers.

    Only the Uniswap-based measures can change with the threshold (Kraken's series does not use it), so
    the table shows the implied series, its comparison with Kraken, and the swap counts.
    One row per threshold; each full run is also saved under results/sensitivity/min_notional_<thr>/.
    """
    rows = []
    for thr in thresholds:
        s = run_analysis(data_dir, Path(results_dir) / "sensitivity" / f"min_notional_{thr}",
                         make_figures=False, min_notional=thr)
        imp, imp_v = s["peaks"]["implied (last price)"], s["peaks"]["implied (VWAP)"]
        exits = s["exits"]["implied (last price)"]
        rows.append({
            "min_notional_usdc": thr,
            "swaps_kept": s["swaps"]["kept"],
            "share_dropped": round(s["swaps"]["dropped"] / s["swaps"]["total"], 4),
            "hourly_rows": s["hourly_rows"],
            "baseline_std_bps": round(s["baseline"]["std"], 2),
            "baseline_band_bps": s["baseline_threshold_bps"],
            "implied_trough_bps": imp["peak_bps"],
            "implied_trough_time": imp["peak_time"],
            "implied_vwap_trough_bps": imp_v["peak_bps"],
            "implied_exit_-200": exits["stays above -200"],
            "implied_exit_-100": exits["stays above -100"],
            "back_in_baseline_band_k1": s["first_sustained_inside_baseline_band"]["1"],
            "back_in_baseline_band_k24": s["first_sustained_inside_baseline_band"]["24"],
            "half_life_hours": s["half_life"]["implied (last price)"]["half_life_hours"],
            "hourly_gap_std_bps": round(s["hourly_gap"]["std"], 1),
            "hourly_corr_changes": round(s["hourly_corr_changes"], 3),
            "minute_gap_std_bps": round(s["minute_gap"]["std"], 1),
        })
    table = pd.DataFrame(rows).set_index("min_notional_usdc")
    out = Path(results_dir) / "tables" / "sensitivity_min_notional.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(out)
    return table
