"""One-off downloader: caches 1-hour Coinbase candles to research/results/cache/.

Run once locally (or in the Research workflow). Takes ~3-4 minutes total because
it pages ~300 candles at a time with a small politeness pause.

    python research/fetch_data.py
"""

from __future__ import annotations

import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import fetch_coinbase_history  # noqa: E402

CACHE = Path(__file__).resolve().parent / "results" / "cache"

# Coinbase did not list SOL/USD before mid-2021; starting earlier just pages
# through empty windows.
JOBS = [
    ("BTC/USD", datetime(2017, 1, 1, tzinfo=timezone.utc)),
    ("ETH/USD", datetime(2017, 1, 1, tzinfo=timezone.utc)),
    ("SOL/USD", datetime(2021, 6, 1, tzinfo=timezone.utc)),
]
END = datetime(2026, 11, 30, 23, 59, tzinfo=timezone.utc)


def main() -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    for symbol, start in JOBS:
        f = CACHE / f"{symbol.replace('/', '-')}_1h.csv"
        if f.exists():
            print(f"= {symbol}: cached at {f}")
            continue
        t0 = time.time()
        print(f"> {symbol}: downloading 1h bars from {start:%Y-%m-%d} ...")
        raw = fetch_coinbase_history(symbol, start, END, granularity=3600, pause=0.04)
        raw.to_csv(f)
        print(f"= {symbol}: {len(raw)} bars in {time.time() - t0:.0f}s -> {f}")


if __name__ == "__main__":
    main()
