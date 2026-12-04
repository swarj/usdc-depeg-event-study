"""Kraken public REST API: individual trades, with per-day caching to parquet.

Kraken's OHLC endpoint only reaches back ~720 candles, so history for March 2023 is built from the
Trades endpoint (up to 1,000 trades per call, paged with a nanosecond cursor).
"""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import requests

URL = "https://api.kraken.com/0/public/Trades"
TRADE_COLUMNS = ["price", "volume", "time", "side", "type", "misc", "trade_id"]


def _get(params: dict, retries: int = 5, pause: float = 2.0):
    """One API call with retries. Kraken reports rate limiting inside the JSON `error` field (HTTP 200)."""
    for attempt in range(retries):
        r = requests.get(URL, params=params, timeout=20)
        r.raise_for_status()
        payload = r.json()
        errs = payload.get("error", [])
        if not errs:
            return payload["result"]
        if any("rate limit" in e.lower() for e in errs):
            time.sleep(pause * (attempt + 1))      # back off and retry
            continue
        raise ValueError(errs)
    raise RuntimeError("Rate-limited too many times")


def fetch_trades(pair: str, start: pd.Timestamp, end: pd.Timestamp, pause: float = 1.5) -> pd.DataFrame:
    """All trades for `pair` (e.g. "USDCUSD", "ETHUSD") from start (inclusive) to end (exclusive)."""
    since, end_s, rows = int(start.timestamp() * 1e9), end.timestamp(), []
    while True:
        result = _get({"pair": pair, "since": since, "count": 1000})
        key = next(k for k in result if k != "last")   # response key can differ from `pair`
        batch, last = result[key], int(result["last"])
        if not batch:
            break
        rows.extend(batch)
        if float(batch[-1][2]) >= end_s or last == since:
            break
        since = last
        time.sleep(pause)
    df = pd.DataFrame([r[:7] for r in rows], columns=TRADE_COLUMNS)
    if df.empty:
        return df
    df[["price", "volume"]] = df[["price", "volume"]].astype(float)
    df["time"] = pd.to_datetime(df["time"].astype(float), unit="s", utc=True)
    return df[(df["time"] >= start) & (df["time"] < end)]


def fetch_trades_by_day(pair: str, start: pd.Timestamp, end: pd.Timestamp, out_dir: Path,
                        pause: float = 1.5, force: bool = False) -> list[Path]:
    """Download one parquet file per UTC day (`{pair}_{YYYY-MM-DD}.parquet`); existing files are skipped."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for day in pd.date_range(start, end, freq="D", inclusive="left"):
        path = out_dir / f"{pair}_{day:%Y-%m-%d}.parquet"
        if force or not path.exists():
            fetch_trades(pair, day, day + pd.Timedelta(days=1), pause=pause).to_parquet(path)
        paths.append(path)
    return paths


def load_trades(directory: Path, pair: str) -> pd.DataFrame:
    """Load all cached files `{pair}_*.parquet` into one DataFrame indexed by trade time (UTC).

    Columns: price (USD per base unit), volume (base units), side ("b"/"s"), type ("m"/"l"), misc, trade_id.
    Any number of files is accepted (one per day, or a single combined file).
    """
    files = sorted(Path(directory).glob(f"{pair}_*.parquet"))
    if not files:
        raise FileNotFoundError(f"No files matching {pair}_*.parquet in {directory}")
    df = pd.concat([pd.read_parquet(f) for f in files])
    df["time"] = pd.to_datetime(df["time"], utc=True)
    if "trade_id" in df.columns:
        df = df.drop_duplicates("trade_id")
    return df.set_index("time").sort_index()
