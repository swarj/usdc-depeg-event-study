"""Figures: overlay of the two measures and the depeg/recovery path."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")        # write files; no display needed
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402


def plot_overlay(w: pd.DataFrame, kr: pd.Series, path: Path) -> None:
    """Implied (Uniswap + Coinbase) vs Kraken USDC deviation from $1, hourly."""
    fig, ax = plt.subplots(figsize=(10, 4))
    w["implied_bps"].plot(ax=ax, label="Uniswap v3 implied (ETH pool vs Coinbase ETH-USD)")
    kr.plot(ax=ax, label="Kraken USDC-USD")
    ax.axhline(0, color="gray", lw=0.8)                  # the $1 peg
    ax.set_ylabel("deviation from $1 (bps)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_recovery(s_imp_full: pd.Series, series: dict, base_thr: float, t0: pd.Timestamp,
                  trough_time: pd.Timestamp, path: Path, view=("2023-03-09", "2023-03-20")) -> None:
    """Left: implied deviation with the baseline noise band. Right: log10 |deviation| since t0 for both venues."""
    fig, ax = plt.subplots(1, 2, figsize=(13, 4))
    s_imp_full.loc[view[0]:view[1]].plot(ax=ax[0], label="implied (last price)")
    ax[0].axhspan(-base_thr, base_thr, color="gray", alpha=0.2, label=f"baseline 99th pct (+/-{base_thr} bps)")
    ax[0].axvline(trough_time, color="red", lw=0.8, ls="--", label="trough")
    ax[0].set_ylabel("deviation from $1 (bps)")
    ax[0].legend()
    for name in ["implied (last price)", "kraken (last price)"]:
        z = series[name].loc[t0:]            # same time origin for both series
        z = z[z < -10]                       # log undefined at/above par; drop near-par noise
        ax[1].plot((z.index - t0) / pd.Timedelta(hours=1), np.log10(z.abs()), label=name)
    ax[1].set_xlabel(f"hours since {t0:%Y-%m-%d %H:%M} UTC")
    ax[1].set_ylabel("log10 |deviation| (bps)")
    ax[1].legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
