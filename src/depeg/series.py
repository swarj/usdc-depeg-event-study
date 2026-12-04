"""Build the hourly and minute price series used in the comparison.

Deviation convention: bps = (price - 1) * 10,000, so -1,000 bps means USDC at $0.90.
"""
from __future__ import annotations

import pandas as pd

from .coinbase import drop_zero_volume


def to_bps(price):
    """USDC price in dollars -> deviation from the $1 peg in basis points."""
    return (price - 1) * 1e4


def vwap(price: pd.Series, vol: pd.Series, freq: str) -> pd.Series:
    """Volume-weighted average price over consecutive windows of length `freq` (e.g. "5min")."""
    return (price * vol).resample(freq).sum() / vol.resample(freq).sum()


def pool_hourly(clean_t: pd.DataFrame) -> pd.DataFrame:
    """Hourly Uniswap ETH price in USDC.

    pool_close : price of the last swap in each hour
    pool_vwap  : average price in the hour weighted by swap size (usdc_notional)
    Hours without swaps are NaN. Index = start of hour, UTC.
    """
    return pd.DataFrame({
        "pool_close": clean_t["eth_price_usdc"].resample("1h").last(),
        "pool_vwap": vwap(clean_t["eth_price_usdc"], clean_t["usdc_notional"], "1h"),
    })


def implied_hourly(pool: pd.DataFrame, eth_usd_hourly: pd.DataFrame) -> pd.DataFrame:
    """Merge the pool's ETH price (USDC) with Coinbase's ETH price (USD) into the implied USDC price.

    Coinbase hours with zero volume are excluded (their price can be stale); the matching pool hours
    drop out through the inner join. Columns:
        pool_close, pool_vwap   ETH price in USDC (Uniswap)
        cex_close               ETH price in USD (Coinbase hourly close)
        implied_usdc_usd        cex_close / pool_close = what one USDC was worth in dollars
        implied_bps             (implied_usdc_usd - 1) * 10,000
    """
    eth_ok = drop_zero_volume(eth_usd_hourly)
    m = pool.join(eth_ok["close"].rename("cex_close"), how="inner")
    m["implied_usdc_usd"] = m["cex_close"] / m["pool_close"]
    m["implied_bps"] = to_bps(m["implied_usdc_usd"])
    return m


def kraken_hourly(kr_trades: pd.DataFrame) -> pd.DataFrame:
    """Kraken USDC-USD hourly bars: open, high, low, close, vwap (USD per USDC) and volume (USDC)."""
    vw = vwap(kr_trades["price"], kr_trades["volume"], "1h")
    hourly = kr_trades["price"].resample("1h").ohlc().join(vw.rename("vwap"))
    hourly["volume"] = kr_trades["volume"].resample("1h").sum()
    return hourly


def minute_series(clean_t: pd.DataFrame, eth_1m: pd.DataFrame, kr_trades: pd.DataFrame):
    """One-minute series used for the exploratory comparisons.

    Returns (pool_1m, imp_1m, kr_1m):
        pool_1m : last Uniswap swap price in each minute (USDC per ETH), NaN if none
        imp_1m  : implied USDC deviation (bps) using Coinbase ETH-USD; only minutes with both inputs
        kr_1m   : Kraken USDC-USD last trade price per minute as deviation (bps); NaN if no trade
    `eth_1m` must already have zero-volume minutes removed.
    """
    pool_1m = clean_t["eth_price_usdc"].resample("1min").last()
    imp_1m = ((eth_1m["close"] / pool_1m).dropna() - 1) * 1e4
    kr_1m = to_bps(kr_trades["price"].resample("1min").last())
    return pool_1m, imp_1m, kr_1m


def last_price_ties(clean_t: pd.DataFrame) -> pd.DataFrame:
    """How ambiguous is each hour's "last swap"?

    Several swaps can share the final block timestamp of an hour, so the hourly last price depends on their
    order. For each hour: n_at_last_ts = swaps at the final timestamp, price_range_bps = spread of their prices
    (bps of the mean price). A large spread means the last-price series is sensitive to tie-breaking;
    VWAP-based series are not affected.
    """
    df = clean_t[["eth_price_usdc"]].copy()
    df["hour"] = df.index.floor("1h")
    df["ts"] = df.index
    last_ts = df.groupby("hour")["ts"].transform("max")
    g = df[df["ts"] == last_ts].groupby("hour")["eth_price_usdc"]
    return pd.DataFrame({"n_at_last_ts": g.size(),
                         "price_range_bps": (g.max() - g.min()) / g.mean() * 1e4})
