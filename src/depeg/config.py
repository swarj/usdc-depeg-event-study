"""Central configuration: dates, pools, thresholds and file locations.

Every judgment call in the analysis (dust filter, thresholds, staleness limit, baseline window)
lives here so it can be reported in one place and changed without touching the logic.
All timestamps are UTC.
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

# --------------------------------------------------------------------------- paths
ROOT = Path(os.environ.get("DEPEG_ROOT", Path(__file__).resolve().parents[2]))
DATA_DIR = Path(os.environ.get("DEPEG_DATA_DIR", ROOT / "data"))
RESULTS_DIR = Path(os.environ.get("DEPEG_RESULTS_DIR", ROOT / "results"))


def raw_dir(data_dir: Path = DATA_DIR) -> Path:
    return Path(data_dir) / "raw"


def processed_dir(data_dir: Path = DATA_DIR) -> Path:
    return Path(data_dir) / "processed"


# File names (see data/README.md for the full manifest)
RAW_SWAPS_FILE = "swaps_raw.parquet"          # data/raw/      hex-encoded Uniswap Swap logs from BigQuery
DECODED_SWAPS_FILE = "swaps_decoded.parquet"  # data/processed/ decoded token amounts (compact)


def utc(ts: str) -> pd.Timestamp:
    return pd.Timestamp(ts, tz="UTC")


# --------------------------------------------------------------------------- windows (end dates exclusive)
WINDOW_START, WINDOW_END = utc("2023-02-09"), utc("2023-04-10")    # +/- 30 days around 2023-03-11
EVENT_START, EVENT_END = utc("2023-03-10"), utc("2023-03-14")      # minute-level Coinbase/Kraken window
KRAKEN_START, KRAKEN_END = utc("2023-03-09"), utc("2023-03-14")    # Kraken USDCUSD trade pull

# pandas label slices (inclusive on both ends, so "2023-03-13" includes all of March 13)
EVENT_SLICE = ("2023-03-10", "2023-03-13")
MINUTE_SLICE = ("2023-03-10", "2023-03-13 23:59")
BASELINE_SLICE = ("2023-02-09", "2023-03-08")     # calm pre-event period
EXTENDED_SLICE = ("2023-03-10", "2023-03-20")     # to check the series STAYS recovered

# --------------------------------------------------------------------------- Uniswap v3
# topic0 of Swap(address,address,int256,int256,uint160,uint128,int24)
SWAP_TOPIC = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
WETH_POOL = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"   # USDC/WETH 0.05%  (token0 = USDC, token1 = WETH)
USDT_POOL = "0x3416cf6c708da44db2624d63ea0aaef7113527c6"   # USDC/USDT 0.01%  (pulled, not used in the findings)
POOLS = [WETH_POOL, USDT_POOL]
USDC_DECIMALS = 6
WETH_DECIMALS = 18

# --------------------------------------------------------------------------- judgment calls
MIN_NOTIONAL = 100            # USDC; swaps smaller than this are dropped (rounding makes their prices unreliable)
MAX_STALE = 2                 # minutes a price may be carried forward on the 1-minute grid
THRESHOLDS = [500, 200, 100]  # bps; recovery thresholds fixed before looking at results
ONSET_BPS = 100               # "onset" = first hour below -100 bps
SUSTAINED_HOURS = [1, 6, 12, 24]
STRESS_BPS = 100              # "stress" = Kraken more than 100 bps below par
AR1_EXIT_BPS = 100            # half-life is fitted from the trough to the final exit above -100 bps
WINDOW_FREQS = ["1min", "5min", "15min", "1h"]
AUTOCORR_LAGS = [1, 5, 15, 60, 180]


# --------------------------------------------------------------------------- data file locations
def coinbase_path(data_dir: Path, granularity: int) -> Path:
    """Cached Coinbase ETH-USD candles, e.g. data/raw/coinbase/ETH-USD_3600s.parquet."""
    return raw_dir(data_dir) / "coinbase" / f"ETH-USD_{granularity}s.parquet"


def kraken_dir(data_dir: Path) -> Path:
    """Cached Kraken trades: {pair}_{YYYY-MM-DD}.parquet files, e.g. USDCUSD_2023-03-09.parquet."""
    return raw_dir(data_dir) / "kraken"
