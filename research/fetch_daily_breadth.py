"""Widen the research universe: daily bars for every liquid USD pair we can get.

Coinbase Exchange's public candles endpoint is free and needs no key. Daily
granularity returns 300 bars per request, so ~13 requests covers 2016-2026.

Names that are delisted today cannot be fetched here; those come from the
Binance archive already cached (see results/dead_coins.json) and are included
by the study, not excluded.

    python research/fetch_daily_breadth.py            # daily, whole universe
    python research/fetch_daily_breadth.py --tf 4h    # 4h core panel, last 4y

Caches to research/results/cache/<SYM>_1d_raw.csv (or _4h_raw.csv), skipped if
the file already exists.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import fetch_coinbase_history  # noqa: E402

CACHE = Path(__file__).resolve().parent / "results" / "cache"

# 30 survivors already cached + these. Deliberately includes pairs that have
# since fallen out of favour (EOS, XTZ, ZEC, DASH, KSM, FLOW) so the study is
# not only today's winners.
DAILY = [
    "ZEC/USD", "DASH/USD", "BAT/USD", "MANA/USD", "SAND/USD", "GALA/USD",
    "CHZ/USD", "ENJ/USD", "1INCH/USD", "SUSHI/USD", "YFI/USD", "BAL/USD",
    "ANKR/USD", "KNC/USD", "NMR/USD", "ICP/USD", "KSM/USD", "ARB/USD",
    "OP/USD", "APT/USD", "INJ/USD", "IMX/USD", "LDO/USD", "SEI/USD",
    "TIA/USD", "PEPE/USD", "WIF/USD", "JUP/USD", "PYTH/USD", "RENDER/USD",
    "ONDO/USD", "FET/USD", "ROSE/USD", "CTSI/USD", "KAVA/USD", "FLOW/USD",
    "MINA/USD", "LPT/USD", "STX/USD", "WLD/USD", "BONK/USD", "FLOKI/USD",
    "POL/USD", "CRO/USD", "SUI/USD",
]

CORE_4H = [
    "BTC/USD", "ETH/USD", "SOL/USD", "XRP/USD", "ADA/USD", "DOGE/USD",
    "LINK/USD", "LTC/USD", "BCH/USD", "AVAX/USD", "DOT/USD", "MATIC/USD",
]

START = datetime(2016, 6, 1, tzinfo=timezone.utc)
END = datetime(2026, 11, 30, 23, 59, tzinfo=timezone.utc)
START_4H = datetime(2022, 12, 1, tzinfo=timezone.utc)


def run(symbols, granularity, start, suffix, pause):
    CACHE.mkdir(parents=True, exist_ok=True)
    ok, failed = 0, []
    for symbol in symbols:
        f = CACHE / f"{symbol.replace('/', '-')}_{suffix}.csv"
        if f.exists():
            print(f"= {symbol}: cached", flush=True)
            ok += 1
            continue
        t0 = time.time()
        try:
            df = fetch_coinbase_history(symbol, start, END, granularity=granularity,
                                        pause=pause)
        except Exception as exc:
            print(f"! {symbol}: {type(exc).__name__}: {str(exc)[:80]}", flush=True)
            failed.append(symbol)
            continue
        if len(df) < 60:
            print(f"! {symbol}: only {len(df)} bars, discarded", flush=True)
            failed.append(symbol)
            continue
        df.to_csv(f)
        print(f"= {symbol}: {len(df)} bars {df.index.min():%Y-%m-%d} -> "
              f"{df.index.max():%Y-%m-%d} ({time.time() - t0:.0f}s)", flush=True)
        ok += 1
    print(f"\n{ok} ok, {len(failed)} failed: {', '.join(failed) if failed else 'none'}")
    return failed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", default="1d", choices=["1d", "4h"])
    a = ap.parse_args()
    if a.tf == "4h":
        run(CORE_4H, 21600, START_4H, "4h_raw", 0.10)
    else:
        run(DAILY, 86400, START, "1d_raw", 0.06)
    return 0


if __name__ == "__main__":
    sys.exit(main())
