"""Compare the on-chain implied USDC price with Kraken's direct price, and diagnose the disagreement."""
from __future__ import annotations

import pandas as pd

from .series import to_bps, vwap


def _as_utc(ts) -> pd.Timestamp:
    """Timestamp or string -> tz-aware UTC Timestamp."""
    ts = pd.Timestamp(ts)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


# --------------------------------------------------------------------------- hourly comparison
def hourly_overlay(m: pd.DataFrame, hourly: pd.DataFrame, start: str, end: str):
    """Align the implied (last price) and Kraken (hourly close) deviations over [start, end].

    Returns (w, kr, both, gap):
        w    : slice of m
        kr   : Kraken hourly close deviation, bps
        both : DataFrame with columns "implied" and "kraken" (bps), hours with both
        gap  : implied - kraken (bps)
    """
    w = m.loc[start:end]
    kr = to_bps(hourly["close"]).loc[start:end]
    both = pd.concat([w["implied_bps"].rename("implied"), kr.rename("kraken")], axis=1, sort=True).dropna()
    return w, kr, both, both["implied"] - both["kraken"]


def hourly_vwap_comparison(eth_1m: pd.DataFrame, m: pd.DataFrame, hourly: pd.DataFrame, start: str, end: str):
    """Same comparison with hourly volume-weighted averages instead of last prices.

    Coinbase's hourly VWAP is built from 1-minute candles (so it only exists for the days in eth_1m).
    Returns (cmp, gap_vwap) where cmp has columns implied_vwap and kraken_vwap (bps).
    """
    cb_vwap = vwap(eth_1m["close"], eth_1m["volume"], "1h")
    cmp = pd.concat([((cb_vwap / m["pool_vwap"] - 1) * 1e4).rename("implied_vwap"),
                     to_bps(hourly["vwap"]).rename("kraken_vwap")], axis=1, sort=True).loc[start:end].dropna()
    return cmp, cmp["implied_vwap"] - cmp["kraken_vwap"]


def _secs_before_end(ts: pd.Series) -> pd.Series:
    """Seconds between the end of each hour and the last observation timestamp in that hour."""
    last = ts.resample("1h").max()
    return (last.index.to_series() + pd.Timedelta(hours=1) - last).dt.total_seconds()


def gap_diagnostics(both, gap, hourly, clean_t, m, kr_trades, eth_1m) -> pd.DataFrame:
    """Per-hour context for the gaps: in-hour price ranges, swap counts and last-observation timing."""
    diag = pd.DataFrame({"implied": both["implied"], "kraken": both["kraken"], "gap": gap})
    diag["kraken_range_bps"] = ((hourly["high"] - hourly["low"]) * 1e4).reindex(diag.index)
    hi = clean_t["eth_price_usdc"].resample("1h").max()
    lo = clean_t["eth_price_usdc"].resample("1h").min()
    diag["pool_range_bps"] = ((hi - lo) / m["pool_close"] * 1e4).reindex(diag.index)
    diag["n_swaps"] = clean_t["eth_price_usdc"].resample("1h").count().reindex(diag.index)
    diag["pool_last_obs_sec"] = _secs_before_end(clean_t.index.to_series()).reindex(diag.index)
    diag["kraken_last_obs_sec"] = _secs_before_end(kr_trades.index.to_series()).reindex(diag.index)
    # Coinbase candles only carry minute-start timestamps, so 60 is the smallest possible value
    diag["coinbase_last_obs_sec"] = _secs_before_end(eth_1m.index.to_series()).reindex(diag.index)
    return diag.loc[gap.abs().sort_values(ascending=False).index]


# --------------------------------------------------------------------------- minute-level comparison
def minute_gap(imp_1m: pd.Series, kr_1m: pd.Series, start: str, end: str, max_stale: int):
    """Put both 1-minute series on a common minute grid and take their difference.

    A price is carried forward at most `max_stale` minutes. Returns (grid, imp_g, kr_g, gap_1m);
    gap_1m only has minutes where both series are available.
    """
    grid = pd.date_range(_as_utc(start), _as_utc(end), freq="1min", inclusive="left")
    imp_g = imp_1m.reindex(grid).ffill(limit=max_stale)
    kr_g = kr_1m.reindex(grid).ffill(limit=max_stale)
    return grid, imp_g, kr_g, (imp_g - kr_g).dropna()


def worst_hours_minute_summary(gap: pd.Series, gap_1m: pd.Series, n: int = 5) -> pd.DataFrame:
    """For the n hours with the largest hourly gap, summarise the minute-level gaps inside that hour."""
    rows = []
    for h in gap.abs().nlargest(n).index:
        seg = gap_1m.loc[h: h + pd.Timedelta(minutes=59)]
        rows.append({"hour": h, "hourly_gap": gap[h], "minute_median": seg.median(),
                     "minute_min": seg.min(), "minute_max": seg.max(), "n_minutes": len(seg)})
    return pd.DataFrame(rows)


def window_sweep(eth_1m, clean_t, kr_trades, freqs, start: str, end: str) -> pd.DataFrame:
    """Does the disagreement average out? Std / median |gap| / tail share of the gap for several window lengths."""
    rows = []
    for freq in freqs:
        imp = (vwap(eth_1m["close"], eth_1m["volume"], freq)
               / vwap(clean_t["eth_price_usdc"], clean_t["usdc_notional"], freq) - 1) * 1e4
        krk = to_bps(vwap(kr_trades["price"], kr_trades["volume"], freq))
        g = (imp - krk).loc[start:end].dropna()
        rows.append({"window": freq, "n": len(g), "std": g.std(), "median_abs": g.abs().median(),
                     "share_over_100": (g.abs() > 100).mean(), "max_abs": g.abs().max()})
    return pd.DataFrame(rows)


def spread_proxy(kr_trades: pd.DataFrame, start: str, end: str) -> pd.Series:
    """Rough bid-ask proxy: mean buyer-initiated minus mean seller-initiated Kraken price per minute (bps)."""
    k = kr_trades.loc[start:end]
    buy = k[k["side"] == "b"]["price"].resample("1min").mean()
    sell = k[k["side"] == "s"]["price"].resample("1min").mean()
    return ((buy - sell) * 1e4).dropna()


def persistence(gap_1m: pd.Series, kr_g: pd.Series, grid, lags, stress_bps: float):
    """How long do disagreements last, and are they worse under stress?

    Returns (autocorr, stress_table): autocorrelation of the minute gap at each lag (minutes), and the gap's
    count / median / std for minutes when Kraken is more than stress_bps below par (True) or not (False).
    """
    g1 = gap_1m.reindex(grid)                       # restore NaNs so shifts are in true minutes
    acf = {lag: round(g1.corr(g1.shift(lag)), 2) for lag in lags}
    stress = (kr_g.reindex(g1.index) < -stress_bps).rename("stress")
    return acf, g1.groupby(stress).agg(["count", "median", "std"]).round(1)


def eth_leg_test(eth_k: pd.DataFrame, pool_1m, imp_1m, kr_1m) -> dict:
    """Is the gap coming from Coinbase's ETH price? Re-compute the implied price using Kraken's ETH-USD.

    Returns describe() of (a) the Coinbase-vs-Kraken ETH-leg difference and (b) the remaining gap with
    Kraken's ETH price on the dollar leg, over minutes where all three series exist.
    """
    keth_1m = eth_k["price"].resample("1min").last()
    imp2_1m = ((keth_1m / pool_1m).dropna() - 1) * 1e4
    cmp2 = pd.concat([imp_1m.rename("coinbase_leg"), imp2_1m.rename("kraken_leg"),
                      kr_1m.rename("kraken_usdc")], axis=1, sort=True).dropna()
    return {"eth_leg_difference": (cmp2["coinbase_leg"] - cmp2["kraken_leg"]).describe(),
            "gap_kraken_both_legs": (cmp2["kraken_leg"] - cmp2["kraken_usdc"]).describe()}
