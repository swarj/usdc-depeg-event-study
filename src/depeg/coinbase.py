"""Coinbase Exchange public REST API: candles (used for the dollar price of ETH)."""
from __future__ import annotations

import time
from datetime import timedelta

import pandas as pd
import requests

BASE = "https://api.exchange.coinbase.com"
MAX_CANDLES = 300           # API limit: at most 300 candles per request


def fetch_candles(product_id: str, start, end, granularity: int = 3600, pause: float = 0.25) -> pd.DataFrame:
    """Fetch candles in <=300-candle chunks.

    product_id  : e.g. "ETH-USD"
    start, end  : UTC datetimes/Timestamps (start inclusive, end exclusive)
    granularity : candle length in seconds (3600 = hourly, 60 = one minute)
    Returns a DataFrame indexed by `time` (UTC, START of each candle) with columns
    low, high, open, close (USD) and volume (base asset, ETH for ETH-USD).
    Zero-volume rows can appear and are NOT removed here.
    """
    step = timedelta(seconds=granularity * MAX_CANDLES)
    rows, cursor = [], start
    while cursor < end:
        chunk_end = min(cursor + step, end)
        resp = requests.get(
            f"{BASE}/products/{product_id}/candles",
            params={"start": cursor.isoformat(), "end": chunk_end.isoformat(), "granularity": granularity},
            timeout=15,
        )
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, list):          # error responses come back as a dict
            raise ValueError(f"Unexpected response for {product_id}: {payload}")
        rows.extend(payload)
        cursor = chunk_end
        time.sleep(pause)                          # stay under the public rate limit
    df = pd.DataFrame(rows, columns=["time", "low", "high", "open", "close", "volume"])
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)   # API gives Unix seconds
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)      # chunks can overlap/precede start
    df = df.drop_duplicates("time").sort_values("time")
    df = df[(df["time"] >= start_ts) & (df["time"] < end_ts)].set_index("time")
    return df


def drop_zero_volume(candles: pd.DataFrame) -> pd.DataFrame:
    """Remove candles with no trades (their price can be stale)."""
    return candles[candles["volume"] > 0]
