#!/usr/bin/env python
"""Download / prepare the data files used by the analysis (see data/README.md).

Examples
    # Already have the raw BigQuery pull? Decode it (no credentials needed):
    python scripts/fetch_data.py --source decode

    # Re-pull everything (BigQuery needs: pip install -r requirements-bigquery.txt, plus a Google Cloud project;
    # the Kraken download takes a while):
    GCP_PROJECT=my-project python scripts/fetch_data.py --source all

    # Check the BigQuery cost first (scans nothing):
    GCP_PROJECT=my-project python scripts/fetch_data.py --source bigquery --dry-run

Existing files are skipped unless --force is given.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pandas as pd  # noqa: E402

from depeg import config as C  # noqa: E402
from depeg.coinbase import fetch_candles  # noqa: E402
from depeg.decode import decode_swaps  # noqa: E402
from depeg.kraken import fetch_trades_by_day  # noqa: E402


def do_decode(data_dir: Path, raw_file: Path, force: bool) -> None:
    out = C.processed_dir(data_dir) / C.DECODED_SWAPS_FILE
    if out.exists() and not force:
        print(f"[decode] {out} exists, skipping (use --force to redo)")
        return
    print(f"[decode] reading {raw_file}")
    decoded = decode_swaps(pd.read_parquet(raw_file))
    out.parent.mkdir(parents=True, exist_ok=True)
    decoded.to_parquet(out)
    print(f"[decode] wrote {out} ({len(decoded):,} swaps)")


def do_bigquery(data_dir: Path, project: str | None, dry_run: bool, force: bool, with_ordering: bool = False) -> Path | None:
    from depeg.bq import fetch_swap_logs

    if not project:
        sys.exit("BigQuery needs a Google Cloud project: pass --project or set GCP_PROJECT.")
    if dry_run:
        gb = fetch_swap_logs(project, dry_run=True, with_ordering=with_ordering) / 1e9
        print(f"[bigquery] the query would scan {gb:.1f} GB (the free monthly allowance is about 1,000 GB)")
        return None
    raw_file = C.raw_dir(data_dir) / C.RAW_SWAPS_FILE
    if raw_file.exists() and not force:
        print(f"[bigquery] {raw_file} exists, skipping (use --force to redo)")
        return raw_file
    raw_file.parent.mkdir(parents=True, exist_ok=True)
    df = fetch_swap_logs(project, with_ordering=with_ordering)
    df.to_parquet(raw_file)
    print(f"[bigquery] wrote {raw_file} ({len(df):,} swap events)")
    return raw_file


def do_coinbase(data_dir: Path, force: bool) -> None:
    jobs = [(3600, C.WINDOW_START, C.WINDOW_END), (60, C.EVENT_START, C.EVENT_END)]
    for granularity, start, end in jobs:
        path = C.coinbase_path(data_dir, granularity)
        if path.exists() and not force:
            print(f"[coinbase] {path} exists, skipping")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        df = fetch_candles("ETH-USD", start, end, granularity=granularity)
        df.to_parquet(path)
        print(f"[coinbase] wrote {path} ({len(df):,} candles)")


def do_kraken(data_dir: Path, force: bool, skip_eth: bool) -> None:
    out = C.kraken_dir(data_dir)
    print("[kraken] USDCUSD trades (one file per day)...")
    fetch_trades_by_day("USDCUSD", C.KRAKEN_START, C.KRAKEN_END, out, force=force)
    if not skip_eth:
        print("[kraken] ETHUSD trades (used only for the ETH-leg test; slow)...")
        fetch_trades_by_day("ETHUSD", C.EVENT_START, C.EVENT_END, out, force=force)
    print(f"[kraken] files in {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["all", "decode", "bigquery", "coinbase", "kraken"], default="all")
    ap.add_argument("--data-dir", type=Path, default=C.DATA_DIR)
    ap.add_argument("--project", default=os.environ.get("GCP_PROJECT"), help="Google Cloud project id (or GCP_PROJECT)")
    ap.add_argument("--raw-file", type=Path, help="raw BigQuery parquet to decode (default: data/raw/swaps_raw.parquet)")
    ap.add_argument("--dry-run", action="store_true", help="BigQuery: only report the bytes the query would scan")
    ap.add_argument("--with-log-index", action="store_true",
                    help="BigQuery: also pull log_index/transaction_index (exact order of swaps inside a block)")
    ap.add_argument("--skip-eth", action="store_true", help="Kraken: skip the slow ETHUSD download")
    ap.add_argument("--force", action="store_true", help="re-download / rebuild files that already exist")
    a = ap.parse_args()

    raw_file = a.raw_file or C.raw_dir(a.data_dir) / C.RAW_SWAPS_FILE
    if a.source == "decode":
        do_decode(a.data_dir, raw_file, a.force)
    if a.source in ("bigquery", "all"):
        pulled = do_bigquery(a.data_dir, a.project, a.dry_run, a.force, a.with_log_index)
        if pulled is not None:
            do_decode(a.data_dir, pulled, a.force)
    if a.source in ("coinbase", "all"):
        do_coinbase(a.data_dir, a.force)
    if a.source in ("kraken", "all"):
        do_kraken(a.data_dir, a.force, a.skip_eth)


if __name__ == "__main__":
    main()
