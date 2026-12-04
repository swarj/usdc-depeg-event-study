"""Decode Uniswap v3 Swap logs and build the cleaned swap table for one pool.

A Swap event's `data` field is "0x" followed by five 32-byte words:
    amount0, amount1 (signed int256), sqrtPriceX96, liquidity, tick.
Only the first two are used here. Sign convention: positive = token went INTO the pool, negative = OUT.
Amounts are in each token's smallest unit (USDC: 6 decimals, WETH: 18).
"""
from __future__ import annotations

import pandas as pd

from .config import MIN_NOTIONAL, USDC_DECIMALS, WETH_DECIMALS

WORD_HEX_CHARS = 64          # 32 bytes = 64 hex characters
N_WORDS = 5
ORDERING_COLUMNS = ["log_index", "transaction_index"]   # present only if the BigQuery pull included them


def s256(word_hex: str) -> int:
    """Convert one 64-character hex word to a signed 256-bit integer (two's complement)."""
    x = int(word_hex, 16)
    return x - (1 << 256) if x >= (1 << 255) else x


def decode_swap(data: str) -> tuple[int, int]:
    """Return (amount0, amount1) in raw token units from a Swap event's `data` string."""
    words = [data[2 + WORD_HEX_CHARS * i: 2 + WORD_HEX_CHARS * (i + 1)] for i in range(N_WORDS)]
    return s256(words[0]), s256(words[1])


def decode_swaps(raw: pd.DataFrame) -> pd.DataFrame:
    """Decode raw BigQuery log rows into a compact table.

    Input columns : block_timestamp, block_number, address, data (and optionally log_index, transaction_index)
    Output columns: time (UTC), block_number, pool (address), amount0, amount1 (float64, raw units)
                    (+ log_index / transaction_index when the input has them)
    """
    amounts = [decode_swap(d) for d in raw["data"]]
    out = pd.DataFrame(
        {
            "time": pd.to_datetime(raw["block_timestamp"], utc=True).to_numpy(),
            "block_number": raw["block_number"].to_numpy(),
            "pool": raw["address"].to_numpy(),
            # decode_swap returns Python big ints; float64 is plenty for prices
            "amount0": [a[0] for a in amounts],
            "amount1": [a[1] for a in amounts],
        }
    ).astype({"amount0": "float64", "amount1": "float64"})
    for col in ORDERING_COLUMNS:               # optional: position of the swap inside its block
        if col in raw.columns:
            out[col] = raw[col].to_numpy()
    return out


def prepare_pool_swaps(decoded: pd.DataFrame, pool: str, min_notional: float = MIN_NOTIONAL) -> pd.DataFrame:
    """Swaps of one USDC/WETH pool with an ETH price per swap, dust removed, indexed by time.

    Added columns:
        usdc_notional  : size of the swap in whole USDC (absolute USDC leg)
        eth_price_usdc : USDC paid/received per 1 ETH implied by the swap
    Swaps with usdc_notional < min_notional are dropped. Returns a copy sorted by time (UTC index).

    Ordering matters: several swaps often share one block timestamp, and "the last swap of the hour" (the
    last-price series) depends on their order. If `log_index` is available the order within a block is exact.
    Otherwise ties keep the order of the input file (stable sort), which is reproducible but arbitrary.
    """
    sub = decoded[decoded["pool"] == pool].copy()
    sub["usdc_notional"] = sub["amount0"].abs() / 10 ** USDC_DECIMALS
    sub["eth_price_usdc"] = sub["usdc_notional"] / (sub["amount1"].abs() / 10 ** WETH_DECIMALS)
    sub = sub[sub["usdc_notional"] >= min_notional]
    if "log_index" in sub.columns:
        sub = sub.sort_values(["time", "log_index"], kind="stable")
    else:
        sub = sub.sort_values("time", kind="stable")
    return sub.set_index("time")


def dust_counts(decoded: pd.DataFrame, pool: str, min_notional: float = MIN_NOTIONAL) -> dict:
    """How many swaps the dust filter keeps/drops for one pool (for reporting)."""
    notional = decoded.loc[decoded["pool"] == pool, "amount0"].abs() / 10 ** USDC_DECIMALS
    kept = int((notional >= min_notional).sum())
    return {"total": int(len(notional)), "kept": kept, "dropped": int(len(notional) - kept)}
