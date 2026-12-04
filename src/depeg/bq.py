"""Pull Uniswap v3 Swap event logs from Google's public Ethereum dataset on BigQuery.

Needs a Google Cloud project (the free BigQuery sandbox is enough) and authentication
(`gcloud auth application-default login`, or Colab's auth). The query scans roughly 62 GB
(about 6% of the monthly free allowance), so always check with dry_run=True first.
The google-cloud-bigquery package is imported lazily so the rest of the repo works without it.
"""
from __future__ import annotations

import pandas as pd

from .config import POOLS, SWAP_TOPIC, WINDOW_END, WINDOW_START

TABLE = "bigquery-public-data.goog_blockchain_ethereum_mainnet_us.logs"


ORDERING_COLUMNS = ("log_index", "transaction_index")   # position of the log within its block / transaction


def build_query(start: pd.Timestamp = WINDOW_START, end: pd.Timestamp = WINDOW_END,
                with_ordering: bool = False) -> str:
    """SQL returning one row per Swap event for the pools in config.POOLS (end exclusive).

    with_ordering=True also selects log_index and transaction_index, which makes the order of swaps
    inside one block exact. Confirm both column names in the table schema (a dry run errors if they are wrong).
    """
    cols = "block_timestamp, block_number, address, data" + (", " + ", ".join(ORDERING_COLUMNS) if with_ordering else "")
    return f"""
SELECT {cols}
FROM `{TABLE}`
WHERE block_timestamp >= TIMESTAMP('{start:%Y-%m-%d}')
  AND block_timestamp <  TIMESTAMP('{end:%Y-%m-%d}')
  AND address IN UNNEST(@pools)
  AND topics[SAFE_OFFSET(0)] = '{SWAP_TOPIC}'
"""


def fetch_swap_logs(project: str, dry_run: bool = False, with_ordering: bool = False):
    """Run the query. With dry_run=True returns the number of bytes it WOULD scan (no cost, no data)."""
    try:
        from google.cloud import bigquery
    except ImportError as err:
        raise ImportError("BigQuery support is not installed. Run: pip install -r requirements-bigquery.txt") from err

    client = bigquery.Client(project=project)
    params = [bigquery.ArrayQueryParameter("pools", "STRING", POOLS)]
    job = client.query(
        build_query(with_ordering=with_ordering),
        job_config=bigquery.QueryJobConfig(query_parameters=params, dry_run=dry_run),
    )
    if dry_run:
        return job.total_bytes_processed
    return job.to_dataframe()
