# The March 2023 USDC depeg: on-chain vs off-chain price measurement

When Silicon Valley Bank failed in March 2023, USDC fell well below $1. This project asks **how the depeg
showed up on a decentralized exchange (Uniswap v3) compared with a centralized one (Kraken)**, how quickly
each recovered, and how far the two measures can be trusted to agree.

## Method in one paragraph

Kraken quotes USDC in dollars directly. Uniswap does not, so USDC's dollar value is *backed out*: the Uniswap
USDC/WETH pool says how many USDC buy one ETH, Coinbase says how many dollars buy one ETH, and

> implied USDC/USD = Coinbase ETH-USD price / Uniswap ETH price in USDC

falls below 1 when USDC is cheap. Uniswap swaps come from raw Ethereum event logs (Google BigQuery public
dataset), decoded in Python. Deviations are reported in basis points from $1 (`-1,000 bps` = $0.90), all
times are UTC, and swaps under 100 USDC are dropped because rounding makes their prices unreliable.

<img width="3454" height="2076" alt="usdc_depeg_methodology_final" src="https://github.com/user-attachments/assets/e992608f-ee25-4f6f-8729-0bfc49b15dbf" />


## Headline results

(Quoted from the notebook; the exact values for your run are in `results/summary.json`.)

- **Depth.** The implied series bottomed at about **-1,195 bps (USDC near $0.88) on 2023-03-11 07:00 UTC**;
  Kraken's hourly VWAP bottomed near -1,071 bps in the same hour. In 669 calm hours before the event the
  implied series had a standard deviation of 6.1 bps, so the trough is roughly 197 baseline standard deviations.
- **Recovery timing agrees across venues.** Both stayed within 200 bps of par from **Mar 12 22:00 UTC** and
  within 100 bps from **Mar 13 12:00-13:00 UTC**. The recovery was staged (fast fall, a roughly day-long
  plateau, then step-like drops), so the fitted half-life (about 8 hours, wide interval) is only a crude summary.
- **The measures agree in direction, not exactly in level.** Correlation of hourly changes is about 0.79; the
  gap between them has a standard deviation of roughly 45-50 bps, concentrated in stress, and persists for tens of
  minutes. It is **not** explained by stale closes, the averaging window, bid-ask bounce on Kraken, or the source
  of the ETH dollar price. Its cause is left open.

## Repository layout

```
src/depeg/           the analysis package
  config.py          every judgment call (dust filter, thresholds, windows, pools) in one place
  decode.py          decode Uniswap Swap logs; build the cleaned swap table
  bq.py              BigQuery pull of the raw swap logs
  coinbase.py        Coinbase candles (ETH-USD)
  kraken.py          Kraken trades with per-day caching
  series.py          hourly / minute price series and the implied USDC price
  measures.py        baseline, peak, onset, recovery times, half-life
  compare.py         venue comparison and disagreement diagnostics
  plots.py           figures
  analysis.py        end-to-end run -> tables, figures, summary.json
scripts/
  fetch_data.py      download / decode the data files
  run_analysis.py    run everything from the cached files
  check_reproduction.py   compare results/summary.json with the notebook's recorded numbers
  sensitivity.py     re-run the analysis at several dust-filter thresholds (10 / 100 / 1,000 USDC)
tests/               unit tests + an end-to-end test on synthetic data with a known depeg path
notebooks/           the original exploratory notebook (full commentary, findings and limitations)
reference/           numbers recorded from the notebook, used by check_reproduction.py
data/                see data/README.md (which files are needed and where they come from)
results/             tables, figures and summary.json written by run_analysis.py
```

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

**A. Run from the cached data files (no credentials needed).** Put the files listed in `data/README.md`
in place, then:

```bash
python scripts/run_analysis.py
python scripts/check_reproduction.py        # optional: compare with the notebook's recorded numbers
python scripts/sensitivity.py               # robustness to the dust filter (writes results/tables/sensitivity_min_notional.csv)
```

**B. Rebuild the data yourself.** (Only the BigQuery step needs `pip install -r requirements-bigquery.txt`; the
decode, Coinbase and Kraken steps work with the core requirements.)

```bash
python scripts/fetch_data.py --source decode                 # decode an existing raw BigQuery pull
GCP_PROJECT=<your-project> python scripts/fetch_data.py --source bigquery --dry-run   # check the cost first (~62 GB scan)
GCP_PROJECT=<your-project> python scripts/fetch_data.py --source all                  # BigQuery + Coinbase + Kraken
```

The Kraken download pages through every trade and can take a long time; `--skip-eth` skips the optional ETH-USD
trades. Existing files are never re-downloaded unless `--force` is given.

## Verification

- `pip install -r requirements-dev.txt && pytest` runs the unit tests (hex decoding, dust filter, VWAP, implied
  price, recovery-time rules, half-life) and an end-to-end test. The end-to-end test generates synthetic data from
  a *known* depeg path (trough -1,000 bps, 12-hour decay time) and checks that the pipeline recovers the trough, exit
  times and half-life.
- `scripts/check_reproduction.py` compares the real-data run with the numbers saved in the notebook outputs.

## Limitations (summary; the full list is at the end of the notebook)

One event and one stablecoin, so results are descriptive. The implied price mixes two venues and depends on the
pool's ETH price, so it can pick up non-USDC effects. Only one Uniswap pool is analysed. The main comparison is
hourly (minute data covers Mar 10-13 only); Kraken data covers Mar 9-13 only, so there is no Kraken baseline.
The implied *last-price* series depends on the order of swaps that share a block timestamp, which the saved pull does not record (`results/summary.json` reports how ambiguous this is); VWAP-based results are unaffected, and `fetch_data.py --source bigquery --with-log-index` pulls the exact order. Threshold choices (-500/-200/-100 bps, the 13 bps baseline band, sustained-recovery lengths) are judgment calls, and
the half-life rests on about 50 hourly observations of a staged recovery.

## Data sources

Uniswap v3 swap events: Google BigQuery public Ethereum dataset. ETH-USD candles: Coinbase Exchange public API.
USDC-USD and ETH-USD trades: Kraken public API. Check each provider's terms before redistributing raw data.

## Reproducing from a fresh clone
Install, then fetch_data.py --source coinbase, --source kraken (slow), then run_analysis.py. The decoded swaps are already in the repo, so BigQuery isn't needed.
