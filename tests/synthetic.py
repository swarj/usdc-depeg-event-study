"""Synthetic data with a KNOWN depeg path, used to test the pipeline end to end.

Truth: USDC is at $1 (plus 2 bps of noise) until 2023-03-11 00:00, falls linearly to -1,000 bps at 07:00,
then recovers exponentially with a 12-hour time constant (half-life about 8.3 h). ETH is flat at $1,600.
All venues are generated from this one path, so the pipeline should recover it.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from depeg import config as C

ETH_USD = 1600.0
TROUGH = pd.Timestamp("2023-03-11 07:00", tz="UTC")
TROUGH_BPS = -1000.0
TAU_HOURS = 12.0


def usdc_dev_bps(t: pd.DatetimeIndex, rng: np.random.Generator) -> np.ndarray:
    """True USDC deviation from $1 (bps) at times t."""
    start = pd.Timestamp("2023-03-11 00:00", tz="UTC")
    hours_since_trough = (t - TROUGH) / pd.Timedelta(hours=1)
    dev = np.zeros(len(t))
    ramp = (t >= start) & (t < TROUGH)
    dev[ramp] = TROUGH_BPS * ((t[ramp] - start) / (TROUGH - start))
    after = t >= TROUGH
    dev[after] = TROUGH_BPS * np.exp(-hours_since_trough[after] / TAU_HOURS)
    return dev + rng.normal(0, 2.0, len(t))          # 2 bps of noise


def build(data_dir: Path, seed: int = 0) -> None:
    rng = np.random.default_rng(seed)
    data_dir = Path(data_dir)
    for d in (C.processed_dir(data_dir), C.kraken_dir(data_dir), C.coinbase_path(data_dir, 3600).parent):
        d.mkdir(parents=True, exist_ok=True)

    # ---- Uniswap swaps: one 10,000 USDC swap every 5 minutes, plus a few dust swaps and another pool
    t = pd.date_range(C.WINDOW_START, C.WINDOW_END, freq="5min", inclusive="left")
    usdc = 1 + usdc_dev_bps(t, rng) / 1e4
    pool_price = ETH_USD / usdc                      # USDC per ETH on the pool
    notional = np.full(len(t), 10_000.0)
    swaps = pd.DataFrame({
        "time": t, "block_number": np.arange(len(t)), "pool": C.WETH_POOL,
        "amount0": notional * 1e6, "amount1": -(notional / pool_price) * 1e18,
    })
    dust = swaps.iloc[::500].copy()                  # tiny swaps that must be filtered out
    dust["amount0"], dust["amount1"] = 5e6, -1e15
    other = swaps.iloc[::50].copy()
    other["pool"] = C.USDT_POOL
    pd.concat([swaps, dust, other]).to_parquet(C.processed_dir(data_dir) / C.DECODED_SWAPS_FILE)

    # ---- Coinbase ETH-USD: hourly (with 3 zero-volume hours on Mar 4) and 1-minute for the event days
    h = pd.date_range(C.WINDOW_START, C.WINDOW_END, freq="1h", inclusive="left")
    eth_h = pd.DataFrame({"low": ETH_USD, "high": ETH_USD, "open": ETH_USD, "close": ETH_USD, "volume": 100.0}, index=h)
    eth_h.index.name = "time"
    eth_h.loc[pd.date_range("2023-03-04 18:00", periods=3, freq="1h", tz="UTC"), "volume"] = 0.0
    eth_h.to_parquet(C.coinbase_path(data_dir, 3600))
    mi = pd.date_range(C.EVENT_START, C.EVENT_END, freq="1min", inclusive="left")
    eth_m = pd.DataFrame({"low": ETH_USD, "high": ETH_USD, "open": ETH_USD, "close": ETH_USD, "volume": 5.0}, index=mi)
    eth_m.index.name = "time"
    eth_m.to_parquet(C.coinbase_path(data_dir, 60))

    # ---- Kraken: USDCUSD every 20 s (Mar 9-13, one file per day), ETHUSD every 30 s (Mar 10-13)
    def write_trades(pair, start, end, every, price_fn):
        ts = pd.date_range(start, end, freq=every, inclusive="left")
        df = pd.DataFrame({
            "price": price_fn(ts), "volume": 1000.0, "time": ts,
            "side": np.where(np.arange(len(ts)) % 2 == 0, "b", "s"), "type": "m", "misc": "",
            "trade_id": np.arange(len(ts)),
        })
        for day, part in df.groupby(df["time"].dt.floor("D")):
            part.to_parquet(C.kraken_dir(data_dir) / f"{pair}_{day:%Y-%m-%d}.parquet")

    write_trades("USDCUSD", C.KRAKEN_START, C.KRAKEN_END, "20s",
                 lambda ts: np.round(1 + usdc_dev_bps(ts, rng) / 1e4, 4))        # Kraken ticks at $0.0001
    write_trades("ETHUSD", C.EVENT_START, C.EVENT_END, "30s", lambda ts: np.full(len(ts), ETH_USD))
