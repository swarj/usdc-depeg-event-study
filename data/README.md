# Data files

The analysis needs **eight files** (plus the optional Kraken ETH-USD trades below). Everything else can be regenerated.

## Needed to run `scripts/run_analysis.py`

| Path (relative to the repo) | What it is | How it is produced | Commit to git? |
|---|---|---|---|
| `data/processed/swaps_decoded.parquet` | Decoded Uniswap v3 swaps for both pools, Feb 9 - Apr 9 2023 (541,909 rows: `time, block_number, pool, amount0, amount1`) | `python scripts/fetch_data.py --source decode` from the raw BigQuery pull | **Yes** if it is under about 50 MB (check the size); otherwise Git LFS or a release asset |
| `data/raw/kraken/USDCUSD_2023-03-09.parquet` ... `USDCUSD_2023-03-13.parquet` (5 files) | Kraken USDC-USD trades, one file per UTC day | `fetch_data.py --source kraken`, or the files you already cached in Drive (`Crypto_Depeg_Raw_Kraken/`) | **Yes** if the total size is reasonable (slow to re-download) |
| `data/raw/coinbase/ETH-USD_3600s.parquet` | Coinbase hourly ETH-USD candles, Feb 9 - Apr 9 (1,440 rows) | `fetch_data.py --source coinbase`, or save the notebook's `eth_usd` | **Yes** (tiny) |
| `data/raw/coinbase/ETH-USD_60s.parquet` | Coinbase 1-minute ETH-USD candles, Mar 10-13 | same | **Yes** (tiny) |

## Optional

| Path | What it is | Notes |
|---|---|---|
| `data/raw/kraken/ETHUSD_*.parquet` | Kraken ETH-USD trades, Mar 10-13 | Only used by the ETH-leg test; the analysis skips that test if the files are missing. **The notebook did not cache this download**, so either save `eth_k` from a live session or re-fetch it (slow). |
| `data/raw/swaps_raw.parquet` | Raw BigQuery pull (hex-encoded `data` column) | Not needed once `swaps_decoded.parquet` exists. It is large and is listed in `.gitignore`. Keep your Drive copy (`usdc_depeg_raw_swaps.parquet`) as the backup; it is the only way to avoid re-running the 62 GB query. |

## Ordering of swaps inside a block (optional re-pull)

Several swaps can share one block timestamp. The hourly *last price* depends on which of them is last, and the
original pull did not record their order (VWAP-based results do not depend on it). To make the order exact, re-pull
with `log_index`:

```bash
GCP_PROJECT=<project> python scripts/fetch_data.py --source bigquery --dry-run --with-log-index   # free; errors if a column name is wrong
GCP_PROJECT=<project> python scripts/fetch_data.py --source bigquery --with-log-index --force
```

That scans about the same 62 GB again. `results/summary.json` (`last_price_ties`) shows how many hours are affected.

## Mapping from the notebook to the repo

| In the notebook / Drive | Save as |
|---|---|
| `/content/drive/MyDrive/usdc_depeg_raw_swaps.parquet` | `data/raw/swaps_raw.parquet`, then run `fetch_data.py --source decode` |
| Drive folder `Crypto_Depeg_Raw_Kraken/*.parquet` | `data/raw/kraken/` (keep the file names) |
| `eth_usd` (hourly Coinbase candles, before any filtering) | `data/raw/coinbase/ETH-USD_3600s.parquet` via `eth_usd.to_parquet(...)` |
| `eth_1m` | `data/raw/coinbase/ETH-USD_60s.parquet` via `eth_1m.to_parquet(...)` |
| `eth_k` (Kraken ETHUSD trades) | `data/raw/kraken/ETHUSD_2023-03-10_to_2023-03-13.parquet` via `eth_k.to_parquet(...)` (any file named `ETHUSD_*.parquet` works) |

## Before you commit

```bash
du -sh data/processed data/raw/*        # sizes
ls -lh data/processed data/raw/kraken
```

- GitHub rejects files over 100 MB and warns above 50 MB. If a file is too big, use Git LFS, attach it to a
  release, or leave it out and let reviewers run `fetch_data.py`.
- Check Kraken's and Coinbase's terms of use before putting raw market data in a **public** repository. If
  unsure, keep the repo private for reviewers or commit only `results/` and the decoded on-chain swaps.
- Commit `results/` (tables, figures, `summary.json`): it is small and lets reviewers see the outputs without running anything.
- Never commit credentials. Pass the Google Cloud project through `GCP_PROJECT` (an environment variable).
