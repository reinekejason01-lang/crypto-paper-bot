"""Cost sensitivity: is a strategy failing because of fees, or because it has no edge?

If a strategy only turns positive at zero cost, it has no tradeable edge -- you
cannot get exchange fees to zero. This runs each strategy's in-sample-selected
parameters over the OUT-OF-SAMPLE window at several per-side cost levels and
reports where (if anywhere) it breaks even.

    python research/cost_sensitivity.py

Writes research/results/cost_sensitivity.json and prints a table.
Pass --tf to limit to one timeframe.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot import Costs, resample_ohlcv, run_backtest as run  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
CACHE = OUT / "cache"
SYMS = ["BTC/USD", "ETH/USD"]
OOS = ("2023-01-01", "2026-11-30 23:59")
BARS_PER_YEAR = {"1Hour": 24 * 365, "4Hour": 6 * 365, "1Day": 365}

# Per-side total cost (fee + slippage). 25 bps/side = the 50 bps round trip used
# throughout the study; 0 = frictionless, an upper bound that cannot be traded.
COST_LEVELS = [0.0, 10.0, 20.0, 25.0]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", default=None, choices=["1Hour", "4Hour", "1Day"])
    args = ap.parse_args(argv)
    timeframes = [args.tf] if args.tf else ["4Hour", "1Hour"]

    results = {}
    for tf in timeframes:
        data = {}
        for s in SYMS:
            raw = pd.read_csv(CACHE / f"{s.replace('/', '-')}_1h.csv", index_col=0, parse_dates=True)
            raw.index = pd.to_datetime(raw.index, utc=True)
            data[s] = resample_ohlcv(raw, tf) if tf != "1Hour" else raw

        chosen = json.loads((OUT / f"results_{tf.lower()}.json").read_text())["chosen"]
        print(f"\n===== {tf}: out-of-sample CAGR by per-side cost =====")
        header = f"{'strategy':<18}" + "".join(f"{c:>9.0f}bps" for c in COST_LEVELS) + "   breakeven/side"
        print(header)
        print("-" * len(header))

        results[tf] = {}
        for name, v in chosen.items():
            row, cagrs = [], []
            for cost in COST_LEVELS:
                c = Costs(fee_bps=cost, slip_bps=0.0, initial_equity=100_000.0, risk_pct=1.0,
                          max_position_pct=25.0, max_positions=2, min_notional=25.0,
                          bars_per_year=BARS_PER_YEAR[tf])
                r = run(data, name, v["params"], c, *OOS)
                row.append({"cost_bps_per_side": cost, "cagr": r.cagr, "sharpe": r.sharpe,
                            "trades": r.trades, "max_drawdown": r.max_drawdown})
                cagrs.append(r.cagr)

            # Linear interpolation of the zero crossing between cost levels.
            breakeven = None
            for (a, ca), (b, cb) in zip(zip(COST_LEVELS, cagrs), list(zip(COST_LEVELS, cagrs))[1:]):
                if ca >= 0 >= cb:
                    breakeven = a + (b - a) * (ca / (ca - cb))
                    break
            if breakeven is not None:
                be_label = f"{breakeven:.1f}"
            elif cagrs[0] <= 0:
                be_label = "loses even at 0"
            else:
                be_label = ">25 (still positive)"
            print(f"{name:<18}" + "".join(f"{c*100:>+9.2f}%" for c in cagrs) + f"   {be_label}")
            results[tf][name] = {"by_cost": row, "breakeven_bps_per_side": breakeven,
                                 "cagr_at_zero_cost": cagrs[0], "cagr_at_25bps": cagrs[-1]}

    (OUT / "cost_sensitivity.json").write_text(json.dumps(results, indent=2))
    print(f"\nWrote {OUT}/cost_sensitivity.json")


if __name__ == "__main__":
    main()
