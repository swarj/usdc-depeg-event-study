"""Event-study measures: baseline noise, peak, onset, recovery times and half-life."""
from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm


def baseline_stats(s: pd.Series, start: str, end: str) -> dict:
    """Noise of the series in a calm period (bps): hours, mean, std, p99_abs (99th pct of |dev|), max_abs."""
    b = s.loc[start:end]
    return {"hours": len(b), "mean": b.mean(), "std": b.std(),
            "p99_abs": b.abs().quantile(0.99), "max_abs": b.abs().max()}


def final_exit(s: pd.Series, thr: float):
    """First hour after which the series never goes below -thr bps again.

    Returns NaT if the series is still below -thr at its last observation (not recovered within the
    window), and the first index value if it never went below -thr.
    """
    below = s[s < -thr]
    if below.empty:
        return s.index[0]
    later = s.loc[below.index[-1]:].index
    return later[1] if len(later) > 1 else pd.NaT


def first_sustained(s: pd.Series, thr: float, k: int):
    """First hour after the trough from which this hour and the next k-1 hours all stay above -thr bps.

    The last k-1 observations can never qualify (incomplete window). Returns NaT if no such hour exists.
    """
    ok = (s > -thr).astype(int)
    fwd_ok = ok.rolling(k).min().shift(-(k - 1))   # 1 only if hours [t, t+k-1] are all above -thr
    after = fwd_ok.loc[s.idxmin():]
    hit = after[after == 1]
    return hit.index[0] if len(hit) else pd.NaT


def peak_table(series: dict, onset_bps: float = 100) -> pd.DataFrame:
    """Deepest deviation, its hour, and the first hour below -onset_bps, for each named series."""
    rows = {}
    for name, s in series.items():
        below = s[s < -onset_bps]
        rows[name] = {"peak_bps": round(s.min()), "peak_time": s.idxmin(),
                      f"onset (first < -{onset_bps})": below.index[0] if len(below) else pd.NaT}
    return pd.DataFrame(rows).T


def exit_table(series: dict, thresholds) -> pd.DataFrame:
    """Rows = thresholds, columns = series, values = clock time after which the series stays above -threshold."""
    return pd.DataFrame({
        name: {f"stays above -{t}": final_exit(s, t) for t in thresholds}
        for name, s in series.items()
    })


def ar1_half_life(s: pd.Series, start, end) -> dict:
    """Half-life (hours) of the recovery from an AR(1) fit with no constant.

    Fits dev_t = phi * dev_{t-1} on s[start:end] (HAC standard errors); half-life = ln(0.5)/ln(phi),
    defined for 0 < phi < 1 (a confidence-interval end at/above 1 gives NaN: no finite half-life ruled out).
    """
    seg = s.loc[start:end].dropna()
    y, x = seg.iloc[1:].values, seg.iloc[:-1].values
    fit = sm.OLS(y, x).fit(cov_type="HAC", cov_kwds={"maxlags": 3})
    phi, (lo, hi) = fit.params[0], fit.conf_int()[0]

    def hl(p):
        return np.log(0.5) / np.log(p) if 0 < p < 1 else np.nan

    return {"n_hours": len(seg), "phi": round(float(phi), 3), "half_life_hours": round(float(hl(phi)), 1),
            "ci95_hours": (round(float(hl(lo)), 1), round(float(hl(hi)), 1))}
