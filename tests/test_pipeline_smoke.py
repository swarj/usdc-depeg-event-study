"""End-to-end test on synthetic data with a known depeg path (see synthetic.py)."""
import json

import pandas as pd
import pytest

import synthetic
from depeg.analysis import run_analysis


@pytest.fixture(scope="module")
def summary(tmp_path_factory):
    root = tmp_path_factory.mktemp("depeg")
    synthetic.build(root / "data")
    s = run_analysis(root / "data", root / "results")
    s["_root"] = root
    return s


def test_outputs_are_written(summary):
    res = summary["_root"] / "results"
    assert (res / "summary.json").exists()
    for name in ["hourly_implied.csv", "peak_table.csv", "exit_table.csv", "window_sweep.csv", "stress_split.csv"]:
        assert (res / "tables" / name).exists(), name
    for name in ["overlay_implied_vs_kraken.png", "recovery_path.png"]:
        assert (res / "figures" / name).exists(), name
    json.loads((res / "summary.json").read_text())           # valid JSON


def test_dust_swaps_are_dropped_and_zero_volume_hours_excluded(summary):
    assert summary["swaps"]["dropped"] > 0
    assert summary["swaps"]["kept"] + summary["swaps"]["dropped"] == summary["swaps"]["total"]
    assert len(summary["zero_volume_coinbase_hours"]) == 3
    assert summary["hourly_rows"] == 1440 - 3


def test_pipeline_recovers_the_known_trough(summary):
    p = summary["peaks"]["implied (last price)"]
    assert -1010 <= p["peak_bps"] <= -950                                     # truth: -1,000 bps at 07:00
    assert pd.Timestamp(p["peak_time"]) in (pd.Timestamp("2023-03-11 06:00", tz="UTC"),
                                            pd.Timestamp("2023-03-11 07:00", tz="UTC"))
    k = summary["peaks"]["kraken (last price)"]["peak_bps"]
    assert abs(k - p["peak_bps"]) < 30                                        # the two venues agree on the trough


def test_pipeline_recovers_the_known_exit_times(summary):
    # truth: 1000 * exp(-x / 12 h) falls under 200 bps after about 19 h and under 100 bps after about 28 h
    e200 = pd.Timestamp(summary["exits"]["implied (last price)"]["stays above -200"])
    e100 = pd.Timestamp(summary["exits"]["implied (last price)"]["stays above -100"])
    assert pd.Timestamp("2023-03-12 01:00", tz="UTC") <= e200 <= pd.Timestamp("2023-03-12 05:00", tz="UTC")
    assert pd.Timestamp("2023-03-12 09:00", tz="UTC") <= e100 <= pd.Timestamp("2023-03-12 12:00", tz="UTC")


def test_pipeline_recovers_the_known_half_life(summary):
    hl = summary["half_life"]["implied (last price)"]["half_life_hours"]
    assert 7.0 <= hl <= 10.0                       # truth: 12 h * ln 2 = 8.3 h


def test_venues_agree_when_generated_from_one_truth(summary):
    assert summary["hourly_corr_changes"] > 0.95
    assert abs(summary["hourly_gap"]["min"]) < 40 and abs(summary["hourly_gap"]["max"]) < 40
    assert summary["baseline"]["std"] < 5          # calm period: only the 2 bps of noise
    assert summary["eth_leg"] is not None          # the ETHUSD files are used when present


def test_eth_leg_test_uses_all_aligned_minutes(summary):
    leg = summary["eth_leg"]
    assert leg["eth_leg_difference"]["count"] > 500                 # one row per minute with a pool swap
    assert abs(leg["eth_leg_difference"]["max"]) < 1e-6             # both ETH prices are identical in the synthetic data
    assert leg["gap_kraken_both_legs"]["std"] < 10


def test_sensitivity_table_runs_for_several_thresholds(summary):
    from depeg.analysis import sensitivity_table
    root = summary["_root"]
    t = sensitivity_table(root / "data", root / "results", thresholds=(10, 100, 1000))
    assert list(t.index) == [10, 100, 1000]
    assert t["swaps_kept"].iloc[0] >= t["swaps_kept"].iloc[1] >= t["swaps_kept"].iloc[2]
    # every real swap in the synthetic data is 10,000 USDC, so only the 5 USDC dust is removed by any of these thresholds
    assert t["implied_trough_bps"].nunique() == 1 and t["half_life_hours"].nunique() == 1
    assert (root / "results" / "tables" / "sensitivity_min_notional.csv").exists()
