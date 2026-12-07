#!/usr/bin/env python3
"""Re-test the locked CRT and ORB rules on the venue the bot actually trades.

The head-to-head that chose CRT was run on CFD costs (4 bps per side, 8 bps
round trip). Our venue is an Alpaca paper account holding liquid US ETFs: zero
commission, a spread measured below, and no leverage. This script re-runs both
rules on that venue and cost model and reports gross and net separately.

Data (free, keyless, Yahoo chart endpoint -- the same source research/
fetch_equity.py already uses):

* 5-minute regular-session bars, 60 calendar days back. That is the whole
  history that endpoint serves at this granularity: about 59 sessions.
* hourly bars, 2 years back, for the higher-timeframe bias readings.

Sample honesty: 59 sessions is one quarter in one regime. It can separate a
rule that is 8 bps per trade too expensive from one that is not, and it cannot
prove an edge. The forward test in orb_crt_lane.py is the evidence that counts.

Costs: zero commission, slippage stated at 1 bp per side, spread measured per
symbol with Roll's (1984) estimator on the 5-minute closes. The round trip is
2 * (slip + spread/2) -- charged once per side, in execution.Costs, the same
object the guard uses.

    python research/orb_crt_etf.py
"""

from __future__ import annotations

import json
import math
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import orb_crt_rules as rules          # noqa: E402
from execution import Costs            # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
CACHE = OUT / "cache_intraday"
SYMBOLS = ["QQQ", "SPY", "DIA", "GLD"]
UA = "Mozilla/5.0 (research; 5m ETF bars, one request per symbol)"
URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{s}"
       "?interval={i}&range={r}&includePrePost=false")
SLIP_BPS = 1.0
EQUITY = 10_000.0
RISK_PCT = 1.0
MAX_POSITION_PCT = 25.0


def _json_get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch(symbol: str, interval: str, rng: str) -> pd.DataFrame:
    """Bars as a tz-aware DataFrame, cached on disk so a rerun is identical."""
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{symbol}_{interval}_{rng}.csv"
    if path.exists():
        df = pd.read_csv(path, index_col=0, parse_dates=True)
        df.index = pd.to_datetime(df.index, utc=True)
        return df
    payload = _json_get(URL.format(s=symbol, i=interval, r=rng))
    res = payload["chart"]["result"][0]
    idx = pd.to_datetime(res["timestamp"], unit="s", utc=True)
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame({"open": q["open"], "high": q["high"], "low": q["low"],
                       "close": q["close"], "volume": q["volume"]}, index=idx)
    df = df.dropna()
    df.to_csv(path)
    return df


def roll_spread_bps(bars: pd.DataFrame) -> float:
    """Effective spread from serial covariance of 5-minute returns.

    Roll (1984): bid-ask bounce makes consecutive price changes negatively
    autocovariant, with s = 2*sqrt(-cov). Measured here on within-session
    returns only, so overnight gaps cannot fake a spread.
    """
    r = np.log(bars["close"]).groupby(bars.index.date).diff().dropna()
    pairs = r.groupby(r.index.date)
    covs, weights = [], []
    for _, g in pairs:
        if len(g) < 30:
            continue
        covs.append(float(np.cov(g.iloc[1:].to_numpy(), g.iloc[:-1].to_numpy())[0, 1]))
        weights.append(len(g))
    if not covs:
        return 0.0
    cov = float(np.average(covs, weights=weights))
    return 2.0 * math.sqrt(max(0.0, -cov)) * 10_000.0


def run(symbol: str, bars5: pd.DataFrame, h1: pd.DataFrame, setup: rules.Setup,
        costs: Costs, fill: str = "next_open") -> list[dict]:
    trades = []
    for day, day_df in rules.sessions(bars5):
        trade = rules.find_trade(day_df, h1, setup, fill=fill)
        if trade is None:
            continue
        qty = EQUITY * RISK_PCT / 100.0 / trade["risk"]
        notional = qty * trade["entry"]
        cap = EQUITY * MAX_POSITION_PCT / 100.0
        if notional > cap:
            qty = cap / trade["entry"]
            notional = cap
        direction = 1.0 if trade["side"] == "long" else -1.0
        gross = direction * (trade["exit"] - trade["entry"]) * qty
        net = gross - costs.round_trip_cost(notional)
        risk_usd = qty * trade["risk"]
        trades.append({**trade, "symbol": symbol, "day": str(day),
                       "gross_usd": gross, "net_usd": net,
                       "net_bps": trade["gross_bps"] - costs.round_trip_bps,
                       "net_r": net / risk_usd if risk_usd else 0.0,
                       "notional": notional})
    return trades


def summary(trades: list[dict]) -> dict:
    if not trades:
        return {"n": 0}
    net_bps = np.array([t["net_bps"] for t in trades], float)
    net_usd = np.array([t["net_usd"] for t in trades], float)
    wins = float((net_bps > 0).mean() * 100.0)
    se = float(net_bps.std(ddof=1) / math.sqrt(len(net_bps))) if len(net_bps) > 1 else 0.0
    return {
        "n": len(trades),
        "win_pct": round(wins, 1),
        "avg_net_bps": round(float(net_bps.mean()), 1),
        "se_bps": round(se, 1),
        "sum_net_bps": round(float(net_bps.sum()), 1),
        "avg_net_r": round(float(np.mean([t["net_r"] for t in trades])), 3),
        "total_net_usd": round(float(net_usd.sum()), 2),
        "worst_trade_usd": round(float(net_usd.min()), 2),
        "best_trade_usd": round(float(net_usd.max()), 2),
    }


def buy_hold(bars5: pd.DataFrame, costs: Costs) -> dict:
    s = rules.session_bars(bars5)
    entry, exit_ = float(s["open"].iloc[0]), float(s["close"].iloc[-1])
    gross = (exit_ - entry) / entry * 10_000.0
    return {"gross_bps": round(gross, 1),
            "net_bps": round(gross - costs.round_trip_bps, 1),
            "days": int(len(np.unique(s.index.date)))}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    data, spreads, rows, tail = {}, {}, [], ""
    per_symbol_crt: dict[str, dict] = {}

    for sym in SYMBOLS:
        bars5 = fetch(sym, "5m", "60d")
        h1 = fetch(sym, "1h", "730d")
        data[sym] = (bars5, h1)
        spreads[sym] = roll_spread_bps(bars5)
        costs = Costs(fee_bps=0.0, slip_bps=SLIP_BPS, spread_bps=spreads[sym])
        span = rules.session_bars(bars5)
        days = len(np.unique(span.index.date))
        tail += (f"| {sym} | {days} | {len(span)} | {span.index[0]:%Y-%m-%d} -> "
                 f"{span.index[-1]:%Y-%m-%d} | {spreads[sym]:.2f} | "
                 f"{costs.round_trip_bps:.2f} |\n")
        print(f"{sym}: {days} sessions, spread {spreads[sym]:.2f} bps, "
              f"round trip {costs.round_trip_bps:.2f} bps")

    print("\n=== locked runs, pooled over the four ETFs, net of ETF costs ===")
    for name, setup in rules.SETUPS.items():
        pooled: list[dict] = []
        for sym in SYMBOLS:
            bars5, h1 = data[sym]
            costs = Costs(fee_bps=0.0, slip_bps=SLIP_BPS, spread_bps=spreads[sym])
            trades = run(sym, bars5, h1, setup, costs)
            pooled.extend(trades)
            if setup.name == "crt":
                per_symbol_crt[sym] = {**summary(trades),
                                       "cost_bps": round(costs.round_trip_bps, 2)}
        s = summary(pooled)
        rows.append({"setup": name, "describes": setup.describe(), **s})
        print(f"{name:24s} n={s['n']:3d} win={s.get('win_pct', 0):5.1f}% "
              f"avg={s['avg_net_bps']:+7.1f}bps +-{s['se_bps']:.1f} "
              f"sum={s['sum_net_bps']:+8.1f} net=${s['total_net_usd']:+8.2f}")

    print("\n=== buy and hold, same period, net ===")
    bh = {}
    for sym in SYMBOLS:
        costs = Costs(fee_bps=0.0, slip_bps=SLIP_BPS, spread_bps=spreads[sym])
        bh[sym] = buy_hold(data[sym][0], costs)
        print(f"{sym}: {bh[sym]['gross_bps']:+.0f} bps gross, {bh[sym]['net_bps']:+.1f} net")

    # Sensitivities for the locked winner on this venue.
    winner = min((r for r in rows if r["setup"].startswith("crt")),
                 key=lambda r: -(r.get("sum_net_bps") or -1e9))
    sens = {}
    for label, fill in (("close_fill", "close"), ("next_open", "next_open")):
        pooled = []
        for sym in SYMBOLS:
            p, h = data[sym]
            costs = Costs(fee_bps=0.0, slip_bps=SLIP_BPS, spread_bps=spreads[sym])
            setup = rules.SETUPS[winner["setup"]]
            pooled.extend(run(sym, p, h, setup, costs, fill=fill))
        sens[label] = summary(pooled)
        print(f"sensitivity {winner['setup']} {label}: n={sens[label]['n']} "
              f"avg={sens[label]['avg_net_bps']:+.1f}bps")

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Yahoo Finance chart JSON (free, keyless)",
        "symbols": SYMBOLS,
        "spread_bps": {k: round(v, 3) for k, v in spreads.items()},
        "cost_bps_round_trip": {k: round(2 * (SLIP_BPS + v / 2), 2) for k, v in spreads.items()},
        "slip_bps_per_side": SLIP_BPS,
        "equity": EQUITY,
        "risk_pct": RISK_PCT,
        "rows": rows,
        "crt_per_symbol": per_symbol_crt,
        "buy_hold": bh,
        "sensitivity": sens,
    }
    (OUT / "orb_crt_etf.json").write_text(json.dumps(report, indent=2))

    table = "\n".join(
        f"| {r['setup']} | {r['describes']} | {r['n']} | {r.get('win_pct', 0):.1f}% | "
        f"{r['avg_net_bps']:+.1f} | {r['se_bps']:.1f} | {r['sum_net_bps']:+.1f} | "
        f"{r['avg_net_r']:+.3f} | ${r['total_net_usd']:+.2f} |"
        for r in rows)
    per_mkt = "\n".join(
        f"| {s} | {v['n']} | {v.get('win_pct', 0):.1f}% | {v['avg_net_bps']:+.1f} | "
        f"{v['sum_net_bps']:+.1f} | ${v['total_net_usd']:+.2f} |"
        for s, v in per_symbol_crt.items())
    bh_rows = "\n".join(f"| {s} | {v['gross_bps']:+.0f} | {v['net_bps']:+.1f} | "
                        f"{v['days']} |" for s, v in bh.items())
    md = f"""# CRT and ORB re-measured on our own venue

Generated {report['generated_at']} by `research/orb_crt_etf.py`. Data is Yahoo's
free 5-minute regular-session series (about 60 calendar days, the whole history
that endpoint serves) plus two years of hourly bars for the bias readings.

## Verdict

{winner['setup']} is the best of the locked CRT runs on this venue at
{winner['avg_net_bps']:+.1f} bps per trade (n={winner['n']}, standard error
{winner['se_bps']:.1f} bps). Read the standard error before the average: an
edge has to be several times its own error before it is more than a story.

## Data and measured cost

| Symbol | Sessions | 5m bars | Span | Spread (bps) | Round trip (bps) |
| :--- | ---: | ---: | :--- | ---: | ---: |
{tail}
Cost model: zero commission, {SLIP_BPS:.1f} bps slippage per side, spread
measured per symbol with Roll's estimator on the 5-minute closes. The round trip
is 2 x (slip + spread/2) and is charged once per side by `execution.Costs`, the
same object the risk gate uses.

## Every locked run, net, pooled over the four ETFs

| Run | Rules | Trades | Win | Avg net bps | SE | Sum net bps | Avg net R | Net $ |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
{table}

`$` assumes $10,000 equity, 1% risk per trade, and a 25% per-position cap, with
no compounding. Gross is the same number with the cost line removed.

## CRT per market

| Symbol | Trades | Win | Avg net bps | Sum net bps | Net $ |
| :--- | ---: | ---: | ---: | ---: | ---: |
{per_mkt}

## Buy and hold, same period

| Symbol | Gross bps | Net bps | Sessions |
| :--- | ---: | ---: | ---: |
{bh_rows}

## Sensitivity

- Entry fill: next-open (the default, no lookahead) gives
  {sens['next_open']['avg_net_bps']:+.1f} bps; close-fill (optimistic) gives
  {sens['close_fill']['avg_net_bps']:+.1f} bps over n={sens['close_fill']['n']}.

## What this can and cannot say

- It can say whether a rule that was killed by 8 bps of cost is still negative
  when the cost is about a third of that.
- It cannot prove an edge: ~60 sessions in one regime, four correlated ETFs,
  and a handful of trades per market. Treat the pooled average as an estimate
  with the stated error, not a result.
- The forward paper record in `paper/orb_crt_equity.csv` is the evidence that
  counts, starting from the day the lane was enabled.
"""
    (OUT / "report_orb_crt_etf.md").write_text(md)
    print(f"\nwrote {OUT / 'report_orb_crt_etf.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
