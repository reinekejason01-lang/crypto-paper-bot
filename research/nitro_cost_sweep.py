#!/usr/bin/env python3
"""Every variant at every cost level, including the old 64 bps stress case.

Cost does not change which trades the rules take -- `plan_session` never sees a
price for it -- so each variant is planned once and then priced at every level.
That is not a shortcut around the evidence: the trades are identical at every
bps, and only the money charged against them changes.

The point is not to find the cost that makes the strategy win. It is to find
where the line is: at what round-trip cost the rule set stops losing, whether
the bias filter moves that line, and what stop floor is coherent once the cost
is real rather than assumed.

    python research/nitro_cost_sweep.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cost_model                                # noqa: E402
import nitro_crt as nitro                        # noqa: E402
from research.orb_crt_etf import fetch            # noqa: E402

OUT = Path(__file__).resolve().parent / "results"
SYMBOLS = ["QQQ", "SPY", "GLD", "DIA"]
FLOORS = (0.05, 0.10, 0.15, 0.20, 0.25)
EQUITY = 100_000.0
RISK_PCT = 0.75
MAX_POSITION_PCT = 25.0
BASE = {
    "setup_timeframes": [15, 30, 60],
    "entry_style": "DIRECT",
    "max_trades_per_day": 2,
    "chop": {"bars": 20, "flip_bars": 30, "wick_ratio": 1.01, "body_ratio": 0.0},
}


def trades_for(symbol: str, m5, h1, cfg: dict) -> list[dict]:
    """Every trade the rules take, with the two numbers cost needs: price and risk."""
    from datetime import time
    out = []
    for day, frame in m5.groupby(m5.index.date):
        if day.weekday() >= 5:
            continue
        session = frame.loc[(frame.index.time >= time(9, 30)) & (frame.index.time < time(16, 0))]
        if len(session) < 30:
            continue
        plan = nitro.plan_session(session, h1, day, cfg, None)
        for t in plan.trades:
            qty = EQUITY * RISK_PCT / 100.0 / t["risk"]
            if qty * t["entry"] > EQUITY * MAX_POSITION_PCT / 100.0:
                qty = EQUITY * MAX_POSITION_PCT / 100.0 / t["entry"]
            direction = 1.0 if t["side"] == "long" else -1.0
            out.append({"symbol": symbol,
                        "gross_r": direction * (t["exit"] - t["entry"]) / t["risk"],
                        "cost_per_bp": (t["entry"] / 10_000.0) * qty / (qty * t["risk"])})
    return out


def summarise(trades: list[dict], bps: float) -> dict:
    if not trades:
        return {"n": 0, "sum_r": 0.0, "avg_r": 0.0, "gross_r": 0.0, "cost_r": 0.0,
                "hit": 0.0, "pf": 0.0}
    net = [t["gross_r"] - bps * t["cost_per_bp"] for t in trades]
    gross = sum(t["gross_r"] for t in trades) / len(trades)
    cost = sum(bps * t["cost_per_bp"] for t in trades) / len(trades)
    wins = [r for r in net if r > 0]
    losses = [r for r in net if r < 0]
    pf = (sum(wins) / abs(sum(losses))) if losses else float("inf")
    return {"n": len(trades), "sum_r": round(sum(net), 2), "avg_r": round(gross - cost, 3),
            "gross_r": round(gross, 3), "cost_r": round(cost, 3),
            "hit": round(len(wins) / len(trades), 3), "pf": round(pf, 2)}


def _variant(args):
    """One (floor, policy, symbol) cell in its own process: the planner is the cost."""
    floor, policy, sym = args
    cfg = {**BASE, "min_stop_pct": floor,
           "no_bias_policy": "FIRST_ANY_DIRECTION" if policy == "naked" else "SKIP"}
    m5 = fetch(sym, "5m", "60d").tz_convert(nitro.TZ)
    h1 = fetch(sym, "1h", "730d").tz_convert(nitro.TZ)
    return floor, policy, trades_for(sym, m5, h1, cfg)


def main() -> int:
    from concurrent.futures import ProcessPoolExecutor
    tasks = [(f, p, s) for f in FLOORS for p in ("naked", "bias") for s in SYMBOLS]
    cache: dict = {}
    with ProcessPoolExecutor(max_workers=6) as pool:
        for floor, policy, trades in pool.map(_variant, tasks):
            cache.setdefault((floor, policy), []).extend(trades)
            print(f"  {floor:g} {policy} done ({len(trades)} trades)", flush=True)

    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "default_round_trip_bps": cost_model.DEFAULT_ROUND_TRIP_BPS,
           "sweep": list(cost_model.SWEEP), "floors": list(FLOORS), "cells": {}}
    for floor in FLOORS:
        for policy in ("naked", "bias"):
            trades = cache[(floor, policy)]
            for bps in cost_model.SWEEP:
                out["cells"][f"floor_{floor}|{policy}|bps_{bps:g}"] = summarise(trades, bps)

    print("\nnet R, 59 sessions, four ETFs -- rows are stop floor, columns are round-trip bps")
    print("floor  policy " + "".join(f"{b:>9g}" for b in cost_model.SWEEP) + "     n")
    for floor in FLOORS:
        for policy in ("naked", "bias"):
            line = f"{floor:<6g} {policy:<7}"
            for bps in cost_model.SWEEP:
                line += f"{out['cells'][f'floor_{floor}|{policy}|bps_{bps:g}']['sum_r']:>9.1f}"
            n = out["cells"][f"floor_{floor}|{policy}|bps_{cost_model.DEFAULT_ROUND_TRIP_BPS:g}"]["n"]
            print(line + f"{n:>6}")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "nitro_cost_sweep.json").write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
