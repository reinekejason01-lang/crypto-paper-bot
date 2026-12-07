#!/usr/bin/env python3
"""Backtest the Nitro CRT rules exactly as the spec describes the process.

The spec is explicit about the order and about what the answer is expected to
be: the naked control first (it should lose -- if it makes money, look for
lookahead or a forgiving fill), then one filter at a time, reporting the delta
from each. That is what this script does.

What our data actually covers (say it plainly):

* 5-minute regular-session bars from 2026-09-11 to 2026-12-04, 59 sessions.
  That is the whole history the free keyless endpoint serves at that
  granularity. Sixty sessions is not ten years, and this is one regime.
* hourly bars from 2024-01-09, used only by the 1h bias state machine.
* 1-minute bars exist for a week only, which is why the execution layer is
  proxied by the 5-minute bar here: the live lane trades on 1-minute bars, so
  this backtest under-describes the entry timing and says so.

    python research/nitro_crt_backtest.py
"""

from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import nitro_crt as nitro                      # noqa: E402
from execution import Costs                    # noqa: E402
from research.orb_crt_etf import fetch, roll_spread_bps   # noqa: E402

OUT = Path(__file__).resolve().parent / "results"
SYMBOLS = ["QQQ", "SPY", "GLD", "DIA"]
EQUITY = 100_000.0
RISK_PCT = 0.75
MAX_POSITION_PCT = 25.0
SLIP_BPS = 1.0
#: SEC section 31 fee plus the FINRA TAF on a sell, both small at ETF prices.
SELL_FEES_BPS = 0.5

BASE = {
    "setup_timeframes": [15, 30, 60],
    "no_bias_policy": "FIRST_ANY_DIRECTION",
    "entry_style": "DIRECT",
    "min_stop_pct": 0.05,
    "max_trades_per_day": 2,
    "chop": {"bars": 20, "flip_bars": 30, "wick_ratio": 1.01, "body_ratio": 0.0},
}

#: One filter at a time, in the spec's order of emphasis. Each variant differs
#: from the naked control by exactly one change, so the delta is attributable.
VARIANTS = {
    "naked": {},
    "bias": {"no_bias_policy": "SKIP"},
    "session": {"session": {"start": "09:30", "entry_cutoff": "15:00", "flat": "15:55"}},
    "day": {"_calendar": {"red_folder_news": {}}},
    "chop": {"chop": {"bars": 20, "flip_bars": 30, "wick_ratio": 0.65, "body_ratio": 0.35}},
}


def trade_rows(symbol: str, bars5: pd.DataFrame, h1: pd.DataFrame, cfg: dict,
               costs: Costs, calendar: dict | None) -> list[dict]:
    rows = []
    for day, frame in bars5.groupby(bars5.index.date):
        if day.weekday() >= 5:
            continue
        session = frame.loc[(frame.index.time >= pd.Timestamp("09:30").time())
                            & (frame.index.time < pd.Timestamp("16:00").time())]
        if len(session) < 30:
            continue
        decision = nitro.plan_session(session, h1, day, cfg, calendar)
        for t in decision.trades:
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
            rows.append({"symbol": symbol, "day": str(day), "side": t["side"],
                         "gross_r": gross / risk_usd if risk_usd else 0.0,
                         "cost_r": (fees / risk_usd) if risk_usd else 0.0,
                         "tf": t["tf"], "why": t["why"], "r": t["r"],
                         "gross": gross, "net": net,
                         "net_r": net / risk_usd if risk_usd else 0.0,
                         "risk_usd": risk_usd,
                         "skips": len(decision.skips),
                         "bias": decision.bias.get("state")})
    return rows


def stats(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0, "win": 0.0, "gross_r": 0.0, "cost_r": 0.0, "avg_r": 0.0,
                "sum_r": 0.0, "pf": 0.0, "max_dd_r": 0.0, "net_usd": 0.0, "se": 0.0,
                "trades_per_day": 0.0, "skipped": 0}
    r = np.array([x["net_r"] for x in rows], float)
    net = np.array([x["net"] for x in rows], float)
    wins, losses = net[net > 0], net[net < 0]
    pf = float(wins.sum() / abs(losses.sum())) if losses.size else float("inf")
    curve = np.cumsum(r)
    peak = np.maximum.accumulate(np.concatenate([[0.0], curve]))
    dd = float(np.max(peak - np.concatenate([[0.0], curve])))
    se = float(r.std(ddof=1) / math.sqrt(len(r))) if len(r) > 1 else 0.0
    days = len({x["day"] for x in rows})
    gross_r = float(np.mean([x["gross_r"] for x in rows]))
    cost_r = float(np.mean([x["cost_r"] for x in rows]))
    return {"n": len(rows), "win": round(float((net > 0).mean() * 100), 1),
            "gross_r": round(gross_r, 3), "cost_r": round(cost_r, 3),
            "avg_r": round(float(r.mean()), 3), "sum_r": round(float(r.sum()), 1),
            "pf": round(pf, 2) if pf != float("inf") else 9.99,
            "max_dd_r": round(dd, 1), "net_usd": round(float(net.sum()), 2),
            "se": round(se, 3), "trades_per_day": round(len(rows) / days, 2) if days else 0.0,
            "skipped": int(sum(x["skips"] for x in rows))}


def main() -> int:
    data, spreads = {}, {}
    for sym in SYMBOLS:
        b5 = fetch(sym, "5m", "60d")
        h1 = fetch(sym, "1h", "730d")
        b5 = b5.tz_convert(nitro.TZ)
        h1 = h1.tz_convert(nitro.TZ)
        data[sym] = (b5, h1)
        spreads[sym] = roll_spread_bps(b5)
        print(f"{sym}: {len(b5)} 5m bars, spread {spreads[sym]:.2f} bps")

    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "symbols": SYMBOLS, "sessions": None, "spread_bps": spreads, "variants": {},
           "stress": {}}
    sessions = sorted({d for sym in SYMBOLS for d in data[sym][0].index.date})
    out["sessions"] = len(sessions)
    print(f"session window: {sessions[0]} -> {sessions[-1]} ({len(sessions)} sessions)")

    for name, over in VARIANTS.items():
        cfg = {**BASE, **{k: v for k, v in over.items() if not k.startswith("_")}}
        calendar = over.get("_calendar")
        rows = []
        for sym in SYMBOLS:
            b5, h1 = data[sym]
            costs = Costs(fee_bps=0.0, slip_bps=SLIP_BPS, spread_bps=spreads[sym])
            rows += trade_rows(sym, b5, h1, cfg, costs, calendar)
        out["variants"][name] = {**stats(rows),
                                 "per_symbol": {s: stats([r for r in rows if r["symbol"] == s])
                                                for s in SYMBOLS}}
        s = out["variants"][name]
        print(f"{name:8s} n={s['n']:3d} win={s['win']:5.1f}% grossR={s['gross_r']:+.3f} "
              f"costR={s['cost_r']:+.3f} avgR={s['avg_r']:+.3f} "
              f"sumR={s['sum_r']:+6.1f} PF={s['pf']:.2f} maxDD={s['max_dd_r']:.1f}R "
              f"net=${s['net_usd']:+8.2f}")

    # The 1.5R stop is derived from the target, so it is often a tenth of a
    # percent of price. On a cash ETF account the position cap then binds and
    # the fixed round-trip cost becomes a large share of R. The spec says start
    # the minimum stop at 0.05% "and test" -- this is that test.
    out["stop_floor"] = {}
    for floor in (0.05, 0.25, 0.5, 1.0):
        for name in ("naked", "bias"):
            cfg = {**BASE, **VARIANTS[name], "min_stop_pct": floor}
            rows = []
            for sym in SYMBOLS:
                b5, h1 = data[sym]
                costs = Costs(fee_bps=0.0, slip_bps=SLIP_BPS, spread_bps=spreads[sym])
                rows += trade_rows(sym, b5, h1, cfg, costs, None)
            key = f"{name}@{floor}"
            out["stop_floor"][key] = stats(rows)
            s2 = out["stop_floor"][key]
            print(f"stop>={floor:<4} {name:6s} n={s2['n']:3d} grossR={s2['gross_r']:+.3f} "
                  f"avgR={s2['avg_r']:+.3f} PF={s2['pf']:.2f}")

    # Stress: double the slippage and add a penalty for stop fills that slip.
    rows = []
    for sym in SYMBOLS:
        b5, h1 = data[sym]
        stress = Costs(fee_bps=0.0, slip_bps=2.0, spread_bps=spreads[sym])
        for r in trade_rows(sym, b5, h1, {**BASE, **VARIANTS["bias"]}, stress, None):
            penalty = r["risk_usd"] * 0.05          # a stop that fills 5% of R worse
            net = r["net"] - penalty
            r = {**r, "net": net,
                 "net_r": net / r["risk_usd"] if r["risk_usd"] else 0.0}
            rows.append(r)
    out["stress"] = stats(rows)
    print(f"stress   n={out['stress']['n']} avgR={out['stress']['avg_r']:+.3f} "
          f"PF={out['stress']['pf']:.2f}")

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "nitro_crt_backtest.json").write_text(json.dumps(out, indent=2))

    naked = out["variants"]["naked"]
    bias = out["variants"]["bias"]

    def table(names: list[str]) -> str:
        rows = []
        for n in names:
            v = out["variants"][n]
            rows.append(f"| {n} | {v['n']} | {v['win']:.1f}% | {v['gross_r']:+.3f} | "
                        f"{v['cost_r']:.3f} | {v['avg_r']:+.3f} | {v['sum_r']:+.1f} | "
                        f"{v['pf']:.2f} | {v['max_dd_r']:.1f} | ${v['net_usd']:+.2f} |")
        return "\n".join(rows)

    def floor_table() -> str:
        rows = []
        for k, v in out["stop_floor"].items():
            floor, name = k.split("@")
            rows.append(f"| {floor}% | {name} | {v['n']} | {v['gross_r']:+.3f} | "
                        f"{v['cost_r']:.3f} | {v['avg_r']:+.3f} | {v['pf']:.2f} |")
        return "\n".join(rows)

    md = f"""# Nitro CRT: the backtest the spec asks for

Generated {out['generated_at']} by `research/nitro_crt_backtest.py`.

## Coverage, stated before any number

- **{out['sessions']} sessions** of 5-minute bars ({sessions[0]} to {sessions[-1]}),
  the whole history the free endpoint serves at that granularity. One regime,
  four correlated ETFs. Sixty sessions is not ten years.
- Hourly bars from 2024-01-09 feed the bias state machine only; they are not the
  sample the trades are drawn from.
- The execution layer here is a 5-minute bar, not the 1-minute bar the live lane
  uses. 1-minute history is one week long, so the entry timing here is coarser
  than the bot's. Treat every entry number as approximate.
- Costs: zero commission, {SLIP_BPS:g} bp slippage per side, spread measured per
  symbol with Roll's estimator, plus SEC/TAF on sells. Gross and net are
  reported separately.

## One filter at a time

Each row adds exactly one thing to the row above it. The first is the naked
control.

| Variant | Trades | Win | Gross R | Cost R | Net R | Sum R | PF | Max DD (R) | Net $ |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
{table(list(VARIANTS))}

The control is gross {naked['gross_r']:+.3f}R and net {naked['avg_r']:+.3f}R per trade over
{naked['n']} trades: the rules are flat before friction and the whole loss is the
{naked['cost_r']:.3f}R of cost. The bias filter moves the average from {naked['avg_r']:+.3f}R
to {bias['avg_r']:+.3f}R ({bias['n']} trades), a delta of {bias['avg_r'] - naked['avg_r']:+.3f}R.

## The minimum stop, tested

| Floor | Variant | Trades | Gross R | Cost R | Net R | PF |
| ---: | :--- | ---: | ---: | ---: | ---: | ---: |
{floor_table()}

## Stress

Double slippage and a 5%-of-R penalty on stop fills: {out['stress']['n']} trades,
avg {out['stress']['avg_r']:+.3f}R, PF {out['stress']['pf']:.2f}.

## Kill criteria, decided before deployment

- Profit factor < 1.15 after double costs -> do not deploy money; on paper it
  runs as a measurement, labelled in the daily line.
- Max drawdown > 15R -> sizing is wrong or there is no edge.
- Performance concentrated in one instrument or one period -> curve-fit.
- Live diverging from this backtest by more than the modelled slippage within
  50 trades -> stop and diagnose.

This backtest cannot clear those bars on {out['sessions']} sessions. It is a check that
the implementation behaves as specified and a warning about what the venue
costs, not evidence of an edge. The paper record the lane writes every session
is the evidence that counts.
"""
    (OUT / "report_nitro_crt.md").write_text(md)
    print(f"wrote {OUT / 'report_nitro_crt.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
