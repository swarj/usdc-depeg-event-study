import numpy as np
import pandas as pd

from depeg.compare import minute_gap
from depeg.series import implied_hourly, kraken_hourly, pool_hourly, to_bps, vwap


def test_to_bps():
    assert to_bps(0.90) == (0.90 - 1) * 1e4
    assert round(to_bps(1.0005), 6) == 5.0


def test_vwap_weights_by_volume():
    idx = pd.date_range("2023-03-10", periods=3, freq="20min", tz="UTC")
    price, vol = pd.Series([1.0, 3.0, 5.0], index=idx), pd.Series([1.0, 1.0, 2.0], index=idx)
    assert vwap(price, vol, "1h").iloc[0] == (1 + 3 + 10) / 4


def test_pool_hourly_close_and_vwap():
    idx = pd.to_datetime(["2023-03-10 00:10", "2023-03-10 00:50", "2023-03-10 01:30"], utc=True)
    clean = pd.DataFrame({"eth_price_usdc": [1600.0, 1700.0, 1800.0], "usdc_notional": [100.0, 300.0, 100.0]}, index=idx)
    p = pool_hourly(clean)
    assert p["pool_close"].tolist() == [1700.0, 1800.0]
    assert p["pool_vwap"].iloc[0] == (1600 * 100 + 1700 * 300) / 400


def test_implied_hourly_formula_and_zero_volume_exclusion():
    idx = pd.date_range("2023-03-10", periods=3, freq="1h", tz="UTC")
    pool = pd.DataFrame({"pool_close": [1600.0, 1700.0, 1600.0], "pool_vwap": [1600.0, 1700.0, 1600.0]}, index=idx)
    eth = pd.DataFrame({"close": [1600.0, 1500.0, 1600.0], "volume": [10.0, 10.0, 0.0]}, index=idx)
    m = implied_hourly(pool, eth)
    assert len(m) == 2                                    # the zero-volume hour is dropped
    assert m["implied_usdc_usd"].iloc[1] == 1500 / 1700   # USDC worth less than $1 when it takes more USDC per ETH
    assert round(m["implied_bps"].iloc[1], 6) == round((1500 / 1700 - 1) * 1e4, 6)
    assert m["implied_bps"].iloc[0] == 0


def test_kraken_hourly_bars():
    idx = pd.to_datetime(["2023-03-10 00:05", "2023-03-10 00:20", "2023-03-10 00:40"], utc=True)
    trades = pd.DataFrame({"price": [0.99, 0.95, 0.97], "volume": [10.0, 10.0, 20.0]}, index=idx)
    h = kraken_hourly(trades)
    row = h.iloc[0]
    assert (row["open"], row["high"], row["low"], row["close"]) == (0.99, 0.99, 0.95, 0.97)
    assert round(row["vwap"], 6) == round((0.99 * 10 + 0.95 * 10 + 0.97 * 20) / 40, 6)
    assert row["volume"] == 40


def test_minute_gap_carries_prices_forward_at_most_max_stale():
    idx = pd.date_range("2023-03-10 00:00", periods=6, freq="1min", tz="UTC")
    imp = pd.Series([-10.0], index=idx[:1])
    kr = pd.Series([-4.0, -5.0, -6.0, -7.0, -8.0, -9.0], index=idx)
    grid, imp_g, kr_g, gap = minute_gap(imp, kr, "2023-03-10 00:00", "2023-03-10 00:06", max_stale=2)
    assert len(grid) == 6
    assert gap.index.tolist() == list(idx[:3])           # implied price is carried forward for 2 minutes only
    assert gap.iloc[0] == -6.0


def test_last_price_ties_flags_hours_with_ambiguous_last_swap():
    from depeg.series import last_price_ties
    idx = pd.to_datetime(["2023-03-10 00:10", "2023-03-10 00:50", "2023-03-10 00:50",     # hour 0: two swaps share the last timestamp
                          "2023-03-10 01:30"], utc=True)                                    # hour 1: a single last swap
    clean = pd.DataFrame({"eth_price_usdc": [1600.0, 1600.0, 1616.0, 1650.0], "usdc_notional": [1.0] * 4}, index=idx)
    t = last_price_ties(clean)
    assert t["n_at_last_ts"].tolist() == [2, 1]
    assert round(t["price_range_bps"].iloc[0]) == 100                 # (1616 - 1600) / 1608 = about 100 bps
    assert t["price_range_bps"].iloc[1] == 0
