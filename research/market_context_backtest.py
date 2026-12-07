#!/usr/bin/env python3
"""What would the market-context layer have done to the CRT trades we have?

This is the honesty check the brief asks for, run on the only sessions that
exist: the 60 trading days the free endpoint serves at 5 minutes. It re-plans
each session with the unchanged CRT rules, prices every trade with the same
cost model the Nitro backtest uses, and then asks the context layer -- using
only the bars that had closed at the moment of entry, so there is no lookahead
-- whether it would have taken, shrunk or skipped that trade.

What the numbers mean, stated before they are printed:

* Scaling a trade does not change its R multiple: half the size is half the
  profit and half the cost. So the layer's effect is only visible in the
  portfolio sum, not in the per-trade average, and that is how it is reported.
* Skipping a trade removes its R entirely. The "skipped" table shows what the
  skipped trades would actually have done, so a filter cannot look good by
  skipping winners without that being printed in the same file.

    python research/market_context_backtest.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import market_context as mc                     # noqa: E402
import nitro_crt as nitro                       # noqa: E402
from execution import Costs                     # noqa: E402
from research.orb_crt_etf import fetch, roll_spread_bps   # noqa: E402

OUT = Path(__file__).resolve().parent / "results"
SYMBOLS = ["QQQ", "SPY", "GLD", "DIA"]
EQUITY = 100_000.0
RISK_PCT = 0.75
MAX_POSITION_PCT = 25.0
SLIP_BPS = 1.0
SELL_FEES_BPS = 0.5

#: The strategy as it ships on main. Not a variant -- the live rules.
SHIPPED = {
    "no_bias_policy": "SKIP",
    "min_stop_pct": 0.25,
    "session": {"start": "09:30", "entry_cutoff": "12:00", "flat": "13:00"},
}


def trades_with_context(symbol: str, m5: pd.DataFrame, h1: pd.DataFrame,
                        costs: Costs, conf: dict, floor: float = 0.25) -> list[dict]:
    rows = []
    for day, frame in m5.groupby(m5.index.date):
        if day.weekday() >= 5:
            continue
        session = frame.loc[(frame.index.time >= pd.Timestamp("09:30").time())
                            & (frame.index.time < pd.Timestamp("16:00").time())]
        if len(session) < 30:
            continue
        plan = nitro.plan_session(session, h1, day, {**SHIPPED, "min_stop_pct": floor}, None)
        for t in plan.trades:
            entry_at = t["entry_at"]
            seen = m5.loc[m5.index <= entry_at]          # no lookahead: closed bars only
            ctx = mc.assess(day, seen, conf)
            qty = EQUITY * RISK_PCT / 100.0 / t["risk"]
            notional = qty * t["entry"]
            cap = EQUITY * MAX_POSITION_PCT / 100.0
            if notional > cap:
                qty = cap / t["entry"]
                notional = cap
            direction = 1.0 if t["side"] == "long" else -1.0
            gross = direction * (t["exit"] - t["entry"]) * qty
            fees = costs.round_trip_cost(notional) + (notional * SELL_FEES_BPS / 10_000.0
                                                      if t["side"] == "long" else
                                                      notional * SLIP_BPS / 10_000.0)
            net = gross - fees
            risk_usd = qty * t["risk"]
            rows.append({"symbol": symbol, "day": str(day), "setup": t["setup"],
                         "side": t["side"], "entry_at": str(entry_at),
                         "net": net, "net_r": net / risk_usd if risk_usd else 0.0,
                         "gross_r": gross / risk_usd if risk_usd else 0.0,
                         "cost_r": fees / risk_usd if risk_usd else 0.0,
                         "regime": ctx.regime["name"], "action": ctx.action,
                         "scale": ctx.scale, "why": ctx.why,
                         "nearest_level": ctx.distance.get("nearest")})
    return rows


def summarise(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    net_r = np.array([r["net_r"] for r in rows], float)
    base_r = float(net_r.sum())
    applied = []
    for r in rows:
        applied.append(0.0 if r["action"] == "skip" else r["net_r"] * r["scale"])
    applied_net_r = np.array(applied, float)
    skipped = [r for r in rows if r["action"] == "skip"]
    downsized = [r for r in rows if r["action"] == "downsize"]
    return {
        "n": len(rows),
        "base_sum_r": round(base_r, 2),
        "base_avg_r": round(float(net_r.mean()), 3),
        "context_sum_r": round(float(applied_net_r.sum()), 2),
        "context_avg_r": round(float(applied_net_r.mean()), 3),
        "delta_sum_r": round(float(applied_net_r.sum()) - base_r, 2),
        "skipped": len(skipped),
        "skipped_net_r": round(float(sum(r["net_r"] for r in skipped)), 2),
        "downsized": len(downsized),
        "downsized_net_r": round(float(sum(r["net_r"] for r in downsized)), 2),
        "regimes": {k: int(v) for k, v in
                    pd.Series([r["regime"] for r in rows]).value_counts().items()},
        "actions": {k: int(v) for k, v in
                    pd.Series([r["action"] for r in rows]).value_counts().items()},
    }


def by_regime(rows: list[dict]) -> dict:
    out = {}
    for name in sorted({r["regime"] for r in rows}):
        sel = [r for r in rows if r["regime"] == name]
        out[name] = {"n": len(sel),
                     "avg_r": round(float(np.mean([r["net_r"] for r in sel])), 3),
                     "sum_r": round(float(np.sum([r["net_r"] for r in sel])), 2)}
    return out


def main() -> int:
    data, spreads = {}, {}
    for sym in SYMBOLS:
        m5 = fetch(sym, "5m", "60d").tz_convert(nitro.TZ)
        h1 = fetch(sym, "1h", "730d").tz_convert(nitro.TZ)
        data[sym] = (m5, h1)
        spreads[sym] = roll_spread_bps(m5)
        print(f"{sym}: {len(m5)} 5m bars, spread {spreads[sym]:.2f} bps")

    conf = mc.DEFAULTS
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "symbols": SYMBOLS, "spread_bps": spreads, "runs": {}}
    for floor in (0.25, 0.05):
        rows = []
        for sym in SYMBOLS:
            m5, h1 = data[sym]
            costs = Costs(fee_bps=0.0, slip_bps=SLIP_BPS, spread_bps=spreads[sym])
            rows += trades_with_context(sym, m5, h1, costs, conf, floor)
        days = sorted({r["day"] for r in rows})
        out["runs"][f"floor_{floor}"] = {
            "min_stop_pct": floor, "sessions_with_trades": len(days),
            "summary": summarise(rows), "by_regime": by_regime(rows),
            "per_symbol": {s: summarise([r for r in rows if r["symbol"] == s])
                           for s in SYMBOLS},
            "records": rows}
        s = out["runs"][f"floor_{floor}"]["summary"]
        print(f"\n== min_stop_pct {floor}% ==  sessions with trades: {len(days)}")
        print(f"CRT alone    : n={s['n']:3d} sumR={s['base_sum_r']:+.2f} avgR={s['base_avg_r']:+.3f}")
        print(f"with context : n={s['n']:3d} sumR={s['context_sum_r']:+.2f} "
              f"avgR={s['context_avg_r']:+.3f} delta={s['delta_sum_r']:+.2f}R")
        print(f"skipped {s['skipped']} trade(s) whose real result was {s['skipped_net_r']:+.2f}R")
        print(f"downsized {s['downsized']} trade(s) worth {s['downsized_net_r']:+.2f}R at full size")
        print(f"regimes: {s['regimes']}")
        print("by regime:", out["runs"][f"floor_{floor}"]["by_regime"])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "market_context_shadow.json").write_text(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
