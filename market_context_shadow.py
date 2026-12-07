#!/usr/bin/env python3
"""Shadow runner: read the session, write what the layer WOULD have done.

This never trades and never touches the Nitro lane's state. It fetches the same
bars the lane fetches, re-plans today's session with the unchanged CRT rules
(``nitro.plan_session`` is pure), asks the context layer what it thinks, and
appends one record per symbol per setup to ``paper/market_context_shadow.jsonl``.

The live lane does not import this file and this file does not write anything
the lane reads. That separation is deliberate: a shadow layer that can move the
thing it is measuring is not a shadow layer.

    python market_context_shadow.py            # one snapshot of today
    python market_context_shadow.py --dry-run  # print, write nothing
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime, time as _time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import market_context as mc
import nitro_crt as nitro

ET = ZoneInfo("America/New_York")
LOG_PATH = Path("paper/market_context_shadow.jsonl")
CALENDAR_PATH = Path("calendar_us.json")

URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{s}"
       "?interval={i}&range={r}&includePrePost=true")
UA = "Mozilla/5.0 (crypto-paper-bot; market-context shadow, read-only)"

DEFAULTS = {
    "enabled": True,
    "mode": "shadow",
    "symbols": {"QQQ": "MNQ", "SPY": "MES", "GLD": "MGC", "DIA": "MYM"},
}

#: The rules as they ship. Copied, never changed: the shadow re-plans the same
#: session the lane trades, so its ``would`` notes refer to real setups.
SHIPPED = {"no_bias_policy": "SKIP", "min_stop_pct": 0.25,
           "session": {"start": "09:30", "entry_cutoff": "12:00", "flat": "13:00"}}


def fetch(symbol: str, interval: str, rng: str) -> pd.DataFrame:
    req = urllib.request.Request(URL.format(s=symbol, i=interval, r=rng),
                                 headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=45) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    res = payload["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame({"open": q["open"], "high": q["high"], "low": q["low"],
                       "close": q["close"], "volume": q["volume"]},
                      index=pd.to_datetime(res["timestamp"], unit="s", utc=True))
    return df.dropna().tz_convert(ET)


def _conf(raw: dict | None) -> dict:
    block = (raw or {}).get("market_context") or {}
    return {**DEFAULTS, **block}


def calendar() -> dict:
    try:
        return json.loads(CALENDAR_PATH.read_text())
    except (OSError, ValueError):
        return {}


def snapshot(symbol: str, now: datetime, conf: dict, calendar_data: dict,
             write: bool = True) -> dict:
    day = now.date()
    m5 = fetch(symbol, "5m", "60d")
    h1 = fetch(symbol, "1h", "730d")
    session = m5.loc[m5.index.date == day]
    ctx = mc.assess(day, m5, conf, open_hm=_time(9, 30))
    plan = nitro.plan_session(session, h1, day, SHIPPED, calendar_data)
    notes = mc.shadow_of(plan.trades, ctx)
    rec = {"logged_at": now.isoformat(timespec="seconds"), "symbol": symbol,
           "day": day.isoformat(), "futures": conf["symbols"].get(symbol),
           "context": ctx.as_dict(), "crt_trades": len(plan.trades),
           "crt_skips": sorted({s["code"] for s in plan.skips}),
           "would": notes,
           "changes_nothing": True}
    if write:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
    return rec


def line(recs: list[dict]) -> str:
    if not recs:
        return "CONTEXT-shadow no markets read"
    names = sorted({r["context"]["regime"]["name"] for r in recs})
    actions = sorted({r["context"]["action"] for r in recs})
    trades = sum(r["crt_trades"] for r in recs)
    would = sum(len(r["would"]) for r in recs)
    return (f"CONTEXT-shadow {len(recs)} markets | regime {'/'.join(names)} | "
            f"{'/'.join(actions)} | CRT {trades} trade(s), {would} note(s)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="market-context shadow snapshot")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--now", default=None, help="ISO timestamp, for testing")
    args = ap.parse_args(argv)

    raw = {}
    try:
        raw = json.loads(Path(args.config).read_text())
    except (OSError, ValueError):
        pass
    conf = _conf(raw)
    if not conf["enabled"]:
        print("CONTEXT-shadow disabled in config")
        return 0
    now = (datetime.fromisoformat(args.now) if args.now
           else datetime.now(timezone.utc)).astimezone(ET)
    if now.weekday() >= 5:
        print("CONTEXT-shadow weekend")
        return 0

    recs = []
    for symbol in conf["symbols"]:
        try:
            recs.append(snapshot(symbol, now, conf, calendar(), write=not args.dry_run))
        except Exception as exc:      # a shadow read must never hide the lane
            print(f"CONTEXT-shadow {symbol}: {type(exc).__name__}: {exc}")
    print(line(recs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
