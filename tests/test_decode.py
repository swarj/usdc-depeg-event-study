import pandas as pd
import pytest

from depeg import config as C
from depeg.decode import decode_swap, decode_swaps, dust_counts, prepare_pool_swaps, s256


def word(x: int) -> str:
    """Encode an integer as a 64-character two's-complement hex word."""
    return format(x % (1 << 256), "064x")


def test_s256_boundaries():
    assert s256("0" * 63 + "1") == 1
    assert s256("f" * 64) == -1
    assert s256("8" + "0" * 63) == -(2 ** 255)
    assert s256("7" + "f" * 63) == 2 ** 255 - 1
    assert s256("0" * 64) == 0


def test_decode_swap_round_trip():
    a0, a1 = -1_660_000_000, 10 ** 18                      # pool paid out 1,660 USDC and received 1 ETH
    data = "0x" + word(a0) + word(a1) + word(2 ** 96) + word(10 ** 20) + word(-200000)
    assert decode_swap(data) == (a0, a1)


def _raw_row(ts, a0, a1, address=C.WETH_POOL):
    data = "0x" + word(a0) + word(a1) + word(0) + word(0) + word(0)
    return {"block_timestamp": pd.Timestamp(ts, tz="UTC"), "block_number": 1, "address": address, "data": data}


def test_decode_swaps_table():
    raw = pd.DataFrame([_raw_row("2023-03-11 07:00", -1_660_000_000, 10 ** 18)])
    out = decode_swaps(raw)
    assert list(out.columns) == ["time", "block_number", "pool", "amount0", "amount1"]
    assert out.loc[0, "amount0"] == -1_660_000_000 and out.loc[0, "amount1"] == 1e18
    assert out["amount0"].dtype == "float64"
    assert str(out["time"].dt.tz) == "UTC"


def test_prepare_pool_swaps_price_and_dust_filter():
    raw = pd.DataFrame([
        _raw_row("2023-03-11 07:02", 1_660_000_000, -10 ** 18),          # 1,660 USDC in, 1 ETH out -> 1,660
        _raw_row("2023-03-11 07:01", -3_320_000_000, 2 * 10 ** 18),      # 3,320 USDC out, 2 ETH in  -> 1,660
        _raw_row("2023-03-11 07:03", 5_000_000, -3 * 10 ** 15),          # 5 USDC: dust
        _raw_row("2023-03-11 07:04", 1_000_000_000, -10 ** 18, C.USDT_POOL),   # other pool
    ])
    decoded = decode_swaps(raw)
    clean = prepare_pool_swaps(decoded, C.WETH_POOL, min_notional=100)
    assert len(clean) == 2
    assert clean.index.is_monotonic_increasing                          # sorted by time
    assert clean["eth_price_usdc"].round(6).tolist() == [1660.0, 1660.0]
    assert clean["usdc_notional"].tolist() == [3320.0, 1660.0]
    assert dust_counts(decoded, C.WETH_POOL, 100) == {"total": 3, "kept": 2, "dropped": 1}


def _ties_frame(with_log_index: bool):
    """Two swaps share one block timestamp; the later one in the block (higher log_index) comes FIRST in the file."""
    t = "2023-03-11 07:59"
    rows = [
        {**_raw_row(t, 1_000_000_000, -10 ** 18), "log_index": 7},      # price 1,000 USDC/ETH, later in the block
        {**_raw_row(t, 1_100_000_000, -10 ** 18), "log_index": 2},      # price 1,100 USDC/ETH, earlier in the block
    ]
    raw = pd.DataFrame(rows)
    return raw if with_log_index else raw.drop(columns="log_index")


def test_same_block_swaps_are_ordered_by_log_index_when_available():
    clean = prepare_pool_swaps(decode_swaps(_ties_frame(True)), C.WETH_POOL, min_notional=1)
    assert clean["eth_price_usdc"].tolist() == [1100.0, 1000.0]         # log_index 2 then 7
    assert clean["eth_price_usdc"].iloc[-1] == 1000.0                   # so the LAST swap of the block is the log_index 7 one


def test_same_block_swaps_keep_file_order_without_log_index():
    clean = prepare_pool_swaps(decode_swaps(_ties_frame(False)), C.WETH_POOL, min_notional=1)
    assert clean["eth_price_usdc"].tolist() == [1000.0, 1100.0]         # stable sort: ties keep the file order
