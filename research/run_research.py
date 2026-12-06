"""Strategy research: swing/intraday "income" study, in-sample vs out-of-sample.

Protocol (fixed before looking at any result):
  IS  : 2017-01-01 .. 2022-12-31   (parameter choice happens here only)
  OOS : 2023-01-01 .. 2026-11-30   (touched once, for the report)
  Unseen symbol: SOL/USD (listed mid-2021) is never used for selection.

Deployment rule (also fixed in advance, see `survives`): a strategy is only
deployed if it is positive in-sample AND out-of-sample, OOS Sharpe >= 0.5,
at least 30 OOS trades, and at least 50% of OOS months profitable. Anything
that merely looks good in-sample is reported and not deployed.

Run:  python research/run_research.py --tf 1Hour
      python research/run_research.py --tf 4Hour
      python research/run_research.py --tf 1Day
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import (  # noqa: E402
    Costs,
    GRIDS,
    STRATEGY_SETS,
    performance_extras,
    resample_ohlcv,
    run_backtest as run,
    yearly_returns,
)

IS = ("2017-01-01", "2022-12-31 23:59")
OOS = ("2023-01-01", "2026-11-30 23:59")
FULL = ("2017-01-01", "2026-11-30 23:59")
SELECTION_SYMBOLS = ["BTC/USD", "ETH/USD"]
UNSEEN_SYMBOL = "SOL/USD"
BARS_PER_YEAR = {"1Hour": 24 * 365, "4Hour": 6 * 365, "1Day": 365}
MIN_TRADES_FOR_SELECTION = 15

HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
CACHE = OUT / "cache"

# Costs are deliberately pessimistic vs Alpaca's published crypto taker fee.
COSTS = Costs(fee_bps=20.0, slip_bps=5.0, initial_equity=100_000.0,
              risk_pct=1.0, max_position_pct=25.0, max_positions=2,
              min_notional=25.0, bars_per_year=2190)


def thin(eq: dict, max_points: int = 2000) -> dict:
    """Keep the equity curve readable without committing 80k hourly points."""
    items = list(eq.items())
    if len(items) <= max_points:
        return eq
    step = len(items) // max_points + 1
    kept = items[::step]
    if kept[-1][0] != items[-1][0]:
        kept.append(items[-1])
    return dict(kept)


def survives(is_res, oos_res, oos_extras) -> tuple[bool, str]:
    """The pre-declared bar for actually deploying something."""
    reasons = []
    if is_res.cagr <= 0:
        reasons.append("negative in-sample")
    if oos_res.cagr <= 0:
        reasons.append("negative out-of-sample")
    if oos_res.sharpe < 0.5:
        reasons.append(f"OOS Sharpe {oos_res.sharpe:.2f} < 0.50")
    if oos_res.trades < 30:
        reasons.append(f"only {oos_res.trades} OOS trades (<30)")
    if oos_extras["months_profitable_pct"] < 50.0:
        reasons.append(f"{oos_extras['months_profitable_pct']:.1f}% of months profitable (<50%)")
    return (not reasons), ("; ".join(reasons) if reasons else "passes every gate")


def load_all(timeframe: str):
    syms = SELECTION_SYMBOLS + [UNSEEN_SYMBOL]
    out = {}
    for s in syms:
        f1h = CACHE / f"{s.replace('/', '-')}_1h.csv"
        if not f1h.exists():
            raise SystemExit(f"Missing {f1h}. Run: python research/fetch_data.py")
        raw = pd.read_csv(f1h, index_col=0, parse_dates=True)
        raw.index = pd.to_datetime(raw.index, utc=True)
        df = resample_ohlcv(raw, timeframe) if timeframe != "1Hour" else raw
        out[s] = df
        print(f"  {s:9s} {len(df):6d} {timeframe} bars  {df.index.min():%Y-%m-%d} -> {df.index.max():%Y-%m-%d}")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", default="4Hour", choices=["1Hour", "4Hour", "1Day"])
    args = ap.parse_args(argv)
    tf = args.tf
    costs = Costs(**{**COSTS.__dict__, "bars_per_year": BARS_PER_YEAR[tf]})

    OUT.mkdir(parents=True, exist_ok=True)
    print(f"Loading {tf} bars ...")
    all_data = load_all(tf)
    select_data = {s: all_data[s] for s in SELECTION_SYMBOLS}

    rows, chosen = [], {}
    for name in STRATEGY_SETS[tf]:
        grid = GRIDS[name]
        print(f"\n=== {name} : in-sample selection over {len(grid)} configs ===")
        best = None
        for params in grid:
            r_is = run(select_data, name, params, costs, *IS)
            r_oos = run(select_data, name, params, costs, *OOS)
            print(
                f"  {json.dumps(params, sort_keys=True):<62} "
                f"IS CAGR {r_is.cagr*100:7.2f}% Sh {r_is.sharpe:5.2f} n={r_is.trades:4d} | "
                f"OOS CAGR {r_oos.cagr*100:7.2f}% Sh {r_oos.sharpe:5.2f} DD {r_oos.max_drawdown*100:6.2f}% n={r_oos.trades:4d}"
            )
            rows.append({"strategy": name, "params": params, "split": "is", "tf": tf, **r_is.summary()})
            rows.append({"strategy": name, "params": params, "split": "oos", "tf": tf, **r_oos.summary()})
            score = r_is.sharpe if r_is.trades >= MIN_TRADES_FOR_SELECTION else -99
            if best is None or score > best[0]:
                best = (score, params, r_is, r_oos)

        _, params, r_is, r_oos = best
        print(f"  -> selected on IS: {json.dumps(params, sort_keys=True)} (IS Sharpe {r_is.sharpe})")
        full = run(select_data, name, params, costs, *FULL)
        sol = run({UNSEEN_SYMBOL: all_data[UNSEEN_SYMBOL]}, name, params, costs,
                  str(all_data[UNSEEN_SYMBOL].index.min()), FULL[1])
        oos_extras = performance_extras(r_oos.equity_curve, r_oos.trade_log, costs.initial_equity)
        full_extras = performance_extras(full.equity_curve, full.trade_log, costs.initial_equity)
        ok, why = survives(r_is, r_oos, oos_extras)
        print(f"  -> survives deployment gate? {ok} ({why})")
        chosen[name] = {
            "params": params, "is": r_is, "oos": r_oos, "full": full, "unseen_sol": sol,
            "oos_extras": oos_extras, "full_extras": full_extras,
            "oos_years": yearly_returns(r_oos.equity_curve),
            "full_years": yearly_returns(full.equity_curve),
            "survives": ok, "survive_reason": why,
        }

    # Rank by OOS Sharpe among strategies that pass the deployment gate.
    passing = [k for k, v in chosen.items() if v["survives"]]
    winner = max(passing, key=lambda k: chosen[k]["oos"].sharpe) if passing else None
    print(f"\nWINNER for {tf}: {winner or 'NONE PASSED THE DEPLOYMENT GATE'}")

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "timeframe": tf, "is_window": IS, "oos_window": OOS,
        "costs": costs.__dict__, "all_runs": rows,
        "chosen": {
            k: {
                "params": v["params"],
                "is": v["is"].summary(), "oos": v["oos"].summary(),
                "full": v["full"].summary(), "unseen_sol": v["unseen_sol"].summary(),
                "oos_extras": v["oos_extras"], "full_extras": v["full_extras"],
                "oos_years": v["oos_years"], "full_years": v["full_years"],
                "survives": v["survives"], "survive_reason": v["survive_reason"],
                "oos_trades": v["oos"].trade_log,
                "oos_equity": thin({str(k2): round(v2, 2) for k2, v2 in v["oos"].equity_curve.items()}),
            }
            for k, v in chosen.items()
        },
        "winner": winner,
    }
    suffix = tf.lower()
    (OUT / f"results_{suffix}.json").write_text(json.dumps(payload, indent=2, default=str))

    # ------------------------------------------------------------ report ---
    L = []
    L.append(f"# Strategy research -- {tf} bars (income study)\n")
    L.append(f"_Generated {payload['generated_at']}_\n")
    L.append(f"- Data: Coinbase Exchange 1h candles"
             f"{'' if tf == '1Hour' else f' resampled to {tf}'}; {', '.join(SELECTION_SYMBOLS)}")
    L.append(f"- In-sample (parameters chosen here): {IS[0]} to {IS[1][:10]}")
    L.append(f"- Out-of-sample (touched once): {OOS[0]} to {OOS[1][:10]}")
    L.append(f"- Costs: {costs.fee_bps:.0f} bps fee + {costs.slip_bps:.0f} bps slippage **per side** (50 bps round trip)")
    L.append(f"- Risk: {costs.risk_pct:.1f}% of equity per trade, ATR stop, max {costs.max_position_pct:.0f}% per position, long only, no leverage")
    L.append("- Deployment gate, declared before the run: positive IS **and** OOS, OOS Sharpe >= 0.50, >= 30 OOS trades, >= 50% of OOS months profitable\n")

    L.append("## Out-of-sample income table (2023-2026, after costs)\n")
    L.append("| Strategy | Params | CAGR | Sharpe | Max DD | Win% | Trades/yr | Avg hold | Months + | Worst streak | Avg month | $/mo on $1,000 | R/mo on R10,000 |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for k, v in chosen.items():
        o, x = v["oos"], v["oos_extras"]
        L.append(
            f"| {k} | `{json.dumps(v['params'], sort_keys=True)}` | {o.cagr*100:.2f}% | {o.sharpe:.2f} | "
            f"{o.max_drawdown*100:.2f}% | {o.win_rate*100:.1f}% | {x['trades_per_year']:.1f} | "
            f"{o.avg_trade_hours:.0f}h | {x['months_profitable_pct']:.1f}% | {x['worst_losing_streak']} | "
            f"{x['avg_month_pct']:.2f}% | {x['income_usd_1000_per_month']:+.2f} | {x['income_zar_10000_per_month']:+.2f} |"
        )

    L.append("\n## Income per year on a fixed notional (compounding the average month)\n")
    L.append("| Strategy | $/yr on $1,000 | R/yr on R10,000 | Worst month | Best month |")
    L.append("|---|---|---|---|---|")
    for k, v in chosen.items():
        x = v["oos_extras"]
        L.append(f"| {k} | {x['income_usd_1000_per_year']:+.2f} | {x['income_zar_10000_per_year']:+.2f} | "
                 f"{x['worst_month_pct']:+.2f}% | {x['best_month_pct']:+.2f}% |")

    L.append("\n## In-sample vs out-of-sample (does it generalise?)\n")
    L.append("| Strategy | IS CAGR | IS Sharpe | IS trades | OOS CAGR | OOS Sharpe | OOS trades | Verdict |")
    L.append("|---|---|---|---|---|---|---|---|")
    for k, v in chosen.items():
        i, o = v["is"], v["oos"]
        verdict = "PASSES" if v["survives"] else f"fails: {v['survive_reason']}"
        L.append(f"| {k} | {i.cagr*100:.2f}% | {i.sharpe:.2f} | {i.trades} | {o.cagr*100:.2f}% | "
                 f"{o.sharpe:.2f} | {o.trades} | {verdict} |")

    if winner:
        w = chosen[winner]
        L.append(f"\n## Winner: {winner}\n")
        L.append(f"`{json.dumps(w['params'], sort_keys=True)}`\n")
        L.append("| Window | CAGR | Sharpe | Max DD | Win rate | Trades | Avg hold | Months + | Avg month |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for label, r, x in (("In-sample", w["is"], None), ("Out-of-sample", w["oos"], w["oos_extras"]),
                            ("Full period", w["full"], w["full_extras"])):
            L.append(f"| {label} | {r.cagr*100:.2f}% | {r.sharpe:.2f} | {r.max_drawdown*100:.2f}% | "
                     f"{r.win_rate*100:.1f}% | {r.trades} | {r.avg_trade_hours:.0f}h | "
                     f"{x['months_profitable_pct']:.1f}% | {x['avg_month_pct']:.2f}% |" if x else
                     f"| {label} | {r.cagr*100:.2f}% | {r.sharpe:.2f} | {r.max_drawdown*100:.2f}% | "
                     f"{r.win_rate*100:.1f}% | {r.trades} | {r.avg_trade_hours:.0f}h | - | - |")
        L.append(f"\nIncome: **{w['oos_extras']['income_usd_1000_per_month']:+.2f} USD/month on $1,000** "
                 f"and **{w['oos_extras']['income_zar_10000_per_month']:+.2f} ZAR/month on R10,000**, "
                 f"out of sample, after costs.\n")
        bh = w["full"].buy_hold_cagr
        L.append("Buy & hold over the full period: " + ", ".join(f"{k} {v*100:.2f}% CAGR" for k, v in bh.items()))

        L.append("\n### Out-of-sample by calendar year\n")
        L.append("| Year | Return |")
        L.append("|---|---|")
        for y, v in w["oos_years"].items():
            L.append(f"| {y} | {v*100:.2f}% |")

        s = w["unseen_sol"]
        L.append(f"\n### Unseen symbol: {UNSEEN_SYMBOL} (never used for selection)\n")
        L.append(f"CAGR {s.cagr*100:.2f}%, Sharpe {s.sharpe:.2f}, max DD {s.max_drawdown*100:.2f}%, "
                 f"win rate {s.win_rate*100:.1f}%, {s.trades} trades, avg hold {s.avg_trade_hours:.0f}h\n")
    else:
        L.append("\n## Winner: none\n")
        L.append("No strategy cleared the deployment gate on this timeframe. Nothing was deployed.\n")

    L.append("\n## Every parameter set, both windows\n")
    L.append("| Strategy | Params | IS CAGR | IS Sharpe | IS Trades | OOS CAGR | OOS Sharpe | OOS Trades |")
    L.append("|---|---|---|---|---|---|---|---|")
    for r in rows:
        if r["split"] != "is":
            continue
        m = [x for x in rows if x["split"] == "oos" and x["strategy"] == r["strategy"] and x["params"] == r["params"]][0]
        L.append(f"| {r['strategy']} | `{json.dumps(r['params'], sort_keys=True)}` | {r['cagr']*100:.1f}% | "
                 f"{r['sharpe']:.2f} | {r['trades']} | {m['cagr']*100:.1f}% | {m['sharpe']:.2f} | {m['trades']} |")

    (OUT / f"report_{suffix}.md").write_text("\n".join(L) + "\n")
    print(f"\nWrote {OUT}/results_{suffix}.json and report_{suffix}.md")


if __name__ == "__main__":
    main()
