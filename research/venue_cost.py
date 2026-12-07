#!/usr/bin/env python3
"""What does one round trip actually cost on this venue?

The 64 bps figure this repo used was a design choice, not a measurement: 25 bps
"fee" + 5 bps slippage + 4 bps spread, doubled -- a crypto-retail number from
before the bot traded ETFs. This script measures the same thing on the venue the
bot actually uses.

Three components, each measured or cited:

* **commission** -- cited, not measured: Alpaca charges none on US-listed
  equities and ETFs for self-directed API accounts; the SEC/FINRA fees on a
  sale are fractions of a basis point. See research/results/report_venue_cost.md.
* **spread** -- measured two ways: the one-cent tick as a floor in bps, and
  Roll's serial-covariance estimator on 5-minute bars (which returns 0 here:
  5-minute bars are not tick-bounce dominated, and that failure is reported
  rather than papered over).
* **slippage** -- measured from the bars the backtest uses. Every historical
  entry fills on the next bar's open; the signal is the previous bar's close.
  The difference is the real cost of entering on a break. Stop exits are market
  orders, so a bar that opens beyond the stop pays the gap as well.

    python research/venue_cost.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import nitro_crt as nitro                       # noqa: E402
from research.orb_crt_etf import fetch, roll_spread_bps   # noqa: E402

OUT = Path(__file__).resolve().parent / "results"
SYMBOLS = ["QQQ", "SPY", "GLD", "DIA"]

#: The rules with the narrowest floor, to get every trade the bars contain.
#: This is a measurement of cost per trade, not a recommendation about the floor.
MANY = {**nitro.DEFAULTS, "no_bias_policy": "FIRST_ANY_DIRECTION", "min_stop_pct": 0.05,
        "chop": {"bars": 20, "flip_bars": 30, "wick_ratio": 1.01, "body_ratio": 0.0}}


def measure(symbol: str) -> dict:
    bars = fetch(symbol, "5m", "60d").tz_convert(nitro.TZ)
    session = bars.loc[[t >= pd.Timestamp("09:30").time() and t < pd.Timestamp("12:00").time()
                        for t in bars.index.time]]
    price = float(session["close"].median())
    tick_bps = 0.01 / price * 10_000.0
    entries, stops = [], []
    for day, frame in bars.groupby(bars.index.date):
        if day.weekday() >= 5:
            continue
        frame = frame.loc[(frame.index.time >= pd.Timestamp("09:30").time())
                          & (frame.index.time < pd.Timestamp("16:00").time())]
        if len(frame) < 30:
            continue
        h1 = bars.loc[bars.index.date < day].iloc[-240:]
        plan = nitro.plan_session(frame, h1, day, MANY, None)
        for t in plan.trades:
            idx = frame.index.get_indexer([t["entry_at"]])[0]
            if idx <= 0:
                continue
            signal = float(frame["close"].iloc[idx - 1])
            direction = 1.0 if t["side"] == "long" else -1.0
            entries.append(direction * (float(t["entry"]) - signal) / signal * 10_000.0)
            if t["why"] == "stop":
                bar = frame.loc[t["exit_at"]]
                gap = direction * (float(bar["open"]) - float(t["stop"])) / float(t["stop"])
                stops.append(max(0.0, gap) * 10_000.0)
    return {
        "symbol": symbol, "price": round(price, 2),
        "tick_bps": round(tick_bps, 3),
        "roll_spread_bps": round(roll_spread_bps(session), 3),
        "trades": len(entries),
        "entry_slip_bps_median": round(median(entries), 2) if entries else None,
        "entry_slip_bps_mean": round(sum(entries) / len(entries), 2) if entries else None,
        "entry_slip_bps_p75": round(sorted(entries)[int(0.75 * (len(entries) - 1))], 2)
        if entries else None,
        "stop_gap_bps_median": round(median(stops), 2) if stops else 0.0,
        "stops": len(stops),
    }


def main() -> int:
    rows = [measure(s) for s in SYMBOLS]
    for r in rows:
        print(f"{r['symbol']}: tick {r['tick_bps']:.2f} bps, roll {r['roll_spread_bps']:.2f}, "
              f"entry slip median {r['entry_slip_bps_median']} bps over {r['trades']} trades, "
              f"stop gap {r['stop_gap_bps_median']} bps over {r['stops']} stops")
    entry = [r["entry_slip_bps_median"] for r in rows if r["entry_slip_bps_median"] is not None]
    tick = [r["tick_bps"] for r in rows]
    # Round trip: the entry crossing measured above, plus the same again for the
    # market exit, plus one tick of spread on the side left uncrossed by a limit.
    round_trip = 2 * max(entry) + 2 * max(tick)
    payload = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "symbols": rows,
               "entry_slip_bps_worst_median": max(entry) if entry else None,
               "tick_bps_worst": max(tick),
               "round_trip_bps_conservative": round(round_trip, 2)}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "venue_cost.json").write_text(json.dumps(payload, indent=1))
    print(f"\nconservative round trip: {round_trip:.2f} bps "
          f"(2 x worst entry slip + 2 x worst tick)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
