import numpy as np
import pandas as pd

from depeg.measures import (ar1_half_life, baseline_stats, exit_table, final_exit, first_sustained, peak_table)


def hourly(values, start="2023-03-10"):
    idx = pd.date_range(start, periods=len(values), freq="1h", tz="UTC")
    return pd.Series(values, index=idx, dtype=float)


S = hourly([0, -600, -300, -50, -400, -250, -150, -80, -20, 0])


def test_final_exit_uses_the_LAST_time_below_threshold():
    assert final_exit(S, 200) == S.index[6]       # last below -200 is hour 5 (-250), so exit is hour 6
    assert final_exit(S, 100) == S.index[7]       # last below -100 is hour 6 (-150)
    assert final_exit(S, 500) == S.index[2]       # only hour 1 (-600) is below -500


def test_final_exit_edge_cases():
    assert final_exit(S, 1000) == S.index[0]                  # never below the threshold
    assert pd.isna(final_exit(hourly([0, -400, -300]), 100))  # still below at the last observation


def test_first_sustained_requires_k_consecutive_good_hours():
    s = hourly([0, -600, -30, -20, -500, -10, -10, -10, -10])   # trough at hour 1
    assert first_sustained(s, 50, 1) == s.index[2]
    assert first_sustained(s, 50, 2) == s.index[2]
    assert first_sustained(s, 50, 3) == s.index[5]              # hours 2-4 fail (hour 4 is -500)
    assert pd.isna(first_sustained(s, 50, 5))                   # no complete 5-hour run before the data end


def test_peak_and_exit_tables():
    series = {"a": S, "b": S + 10}
    peaks = peak_table(series, onset_bps=100)
    assert peaks.loc["a", "peak_bps"] == -600 and peaks.loc["a", "peak_time"] == S.index[1]
    assert peaks.loc["a", "onset (first < -100)"] == S.index[1]
    exits = exit_table(series, [200, 100])
    assert exits.loc["stays above -200", "a"] == S.index[6]
    assert list(exits.columns) == ["a", "b"]


def test_baseline_stats():
    s = hourly([1, -1] * 50, start="2023-02-09")
    b = baseline_stats(s, "2023-02-09", "2023-02-20")
    assert b["hours"] == 100 and abs(b["mean"]) < 1e-9 and b["max_abs"] == 1 and b["p99_abs"] == 1


def test_ar1_half_life_recovers_a_known_decay():
    rng = np.random.default_rng(1)
    phi_true = 0.9
    vals = -1000 * phi_true ** np.arange(60) + rng.normal(0, 1.0, 60)
    out = ar1_half_life(hourly(vals), None, None)
    assert abs(out["phi"] - phi_true) < 0.02
    assert abs(out["half_life_hours"] - np.log(0.5) / np.log(phi_true)) < 1.0      # about 6.6 hours
    assert out["n_hours"] == 60
