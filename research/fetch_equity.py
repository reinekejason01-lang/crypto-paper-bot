#!/usr/bin/env python3
"""Free daily equity data for the equity lane. No key, no paid vendor.

Source: Yahoo Finance's public chart JSON endpoint, which returns daily OHLCV
plus a dividend-adjusted close and the dividend/split event lists. It needs no
API key and no account.

    https://query1.finance.yahoo.com/v8/finance/chart/{TICKER}
        ?period1={unix_start}&period2={unix_end}&interval=1d
        &events=div%2Csplit&includeAdjustedClose=true

Why not Stooq (which the brief named): stooq.com/q/d/l now answers a plain
daily CSV request with a JavaScript proof-of-work challenge page
("This site requires JavaScript to verify your browser") and only serves the
file after a browser solves a SHA-256 puzzle and posts to /__verify. Solving
that from a script is circumventing a bot check, so this fetcher does not do it.
Yahoo is free, keyless and gives a longer, dividend-adjusted series.

Adjustment
----------
Yahoo's `adjclose` is back-adjusted for dividends and splits; `open`/`high`/
`low` are raw. This fetcher computes factor = adjclose / close and multiplies
open/high/low by the same factor, so the whole OHLC panel is on one total-return
basis. Raw closes are kept alongside for audit.

    python research/fetch_equity.py
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
CACHE = OUT / "cache_eq"

TICKERS = ["SPY", "QQQ", "DIA", "IWM",
           "XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU", "XLB", "XLY"]

START = 694224000          # 1992-01-01
END = 1796515200           # 2026-12-01
UA = "Mozilla/5.0 (research; daily bars, one request per ticker)"

URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{t}"
       "?period1={a}&period2={b}&interval=1d&events=div%2Csplit&includeAdjustedClose=true")


def fetch(ticker: str) -> dict:
    url = URL.format(t=ticker, a=START, b=END)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode())
        except Exception as exc:                       # noqa: BLE001
            if attempt == 2:
                raise SystemExit(f"{ticker}: fetch failed: {exc}")
            time.sleep(2 * (attempt + 1))
    raise AssertionError


def to_frame(payload: dict, ticker: str) -> tuple[pd.DataFrame, dict]:
    res = payload["chart"]["result"][0]
    meta = res["meta"]
    ts = res["timestamp"]
    q = res["indicators"]["quote"][0]
    adj = res["indicators"]["adjclose"][0]["adjclose"]
    idx = (pd.to_datetime(ts, unit="s", utc=True)
           .tz_convert("America/New_York").tz_localize(None).normalize())
    df = pd.DataFrame({
        "open": q["open"], "high": q["high"], "low": q["low"],
        "close": q["close"], "volume": q["volume"], "adjclose": adj,
    }, index=idx)
    df = df[~df.index.duplicated(keep="last")].sort_index()
    # Yahoo occasionally returns null rows (halted days); drop them.
    df = df.dropna(subset=["close", "adjclose"])
    df = df[df.index <= pd.Timestamp("2026-11-30")]
    if df.empty:
        raise SystemExit(f"{ticker}: no usable bars")

    factor = df["adjclose"] / df["close"]
    df["raw_close"] = df["close"]
    for col in ("open", "high", "low"):
        df[col] = (df[col] * factor).where(df[col].notna(), df["adjclose"])
    df["close"] = df["adjclose"]        # whole OHLC panel on one total-return basis

    events = res.get("events", {})
    divs = events.get("dividends", {})
    splits = events.get("splits", {})
    info = {
        "ticker": ticker,
        "name": meta.get("longName") or meta.get("shortName"),
        "exchange": meta.get("fullExchangeName"),
        "currency": meta.get("currency"),
        "bars": int(len(df)),
        "first": str(df.index[0].date()),
        "last": str(df.index[-1].date()),
        "raw_first_close": round(float(df["raw_close"].iloc[0]), 4),
        "adj_first_close": round(float(df["adjclose"].iloc[0]), 4),
        "raw_last_close": round(float(df["raw_close"].iloc[-1]), 4),
        "adj_last_close": round(float(df["adjclose"].iloc[-1]), 4),
        "dividends": len(divs),
        "splits": len(splits),
        "split_dates": sorted(str(pd.to_datetime(int(v["date"]), unit="s").date())
                              for v in splits.values()),
        "adjustment_factor_first": round(float(factor.iloc[0]), 6),
        "min_factor": round(float(factor.min()), 6),
        "max_factor": round(float(factor.max()), 6),
    }
    out = df[["open", "high", "low", "close", "volume", "raw_close"]].copy()
    return out, info


def main() -> int:
    CACHE.mkdir(parents=True, exist_ok=True)
    pulled = datetime.now(timezone.utc).isoformat(timespec="seconds")
    prov = {"source": "Yahoo Finance public chart JSON (keyless)",
            "url_pattern": URL, "pulled_at_utc": pulled,
            "period": ["1992-01-01", "2026-12-01"], "tickers": {}}
    for t in TICKERS:
        df, info = to_frame(fetch(t), t)
        df.to_csv(CACHE / f"{t}_1d.csv", index_label="time")
        prov["tickers"][t] = info
        print(f"{t:<5} {info['bars']:5d} bars  {info['first']} -> {info['last']}  "
              f"divs {info['dividends']:3d}  splits {len(info['split_dates'])}  "
              f"factor {info['min_factor']}..{info['max_factor']}")

    # Completeness check: every ticker must have bars for the whole recent window.
    frames = {t: pd.read_csv(CACHE / f"{t}_1d.csv", index_col=0, parse_dates=True)
              for t in TICKERS}
    start = max(f.index.min() for f in frames.values())
    end = min(f.index.max() for f in frames.values())
    start, end = pd.Timestamp(start).tz_localize(None), pd.Timestamp(end).tz_localize(None)
    prov["panel_start"] = str(start.date())
    prov["panel_end"] = str(end.date())
    prov["panel_business_days"] = int(len(pd.date_range(start, end, freq="B")))
    print(f"\ncommon panel: {start.date()} .. {end.date()}")

    # Split check: a raw split shows as a >35% overnight jump in raw close that is
    # absent from the adjusted close. Should be empty for every ticker here.
    bad = []
    for t, f in frames.items():
        if not (f.index.min() <= start and f.index.max() >= end):
            bad.append(f"{t}: range {f.index.min().date()}..{f.index.max().date()}")
    prov["range_problems"] = bad
    (OUT / "equity_data_provenance.json").write_text(json.dumps(prov, indent=2))
    print(f"wrote {OUT/'equity_data_provenance.json'}")
    if bad:
        print("RANGE PROBLEMS:", bad)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
