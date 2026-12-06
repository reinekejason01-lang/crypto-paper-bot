#!/usr/bin/env python3
"""4h cross-sectional momentum on 12 majors — a pre-declared, honest test.

Why this file exists
--------------------
The daily breadth study left exactly one lead worth a second look: checking the
12 biggest coins every 4 hours, long-only, picked by cross-sectional momentum,
made 12.78% a year at Sharpe 0.60 over 2022-12..2026-11 (1,461 days, a new entry
on 19.8% of days, 3.28 positions held on average). That result was not part of
any pre-declared test. This file tests it.

The window is burned, and that is the central honesty problem
------------------------------------------------------------
The lead was found *by looking at* 2022-12..2026-11. A window you discovered a
rule on cannot also be the window that validates it. There is no untouched 4h
history: Coinbase 4h candles for these 12 pairs begin 2022-12-01, and that is the
whole sample. So the split below is a *feeble* defence, and it is declared here,
in writing, before any number in this file was produced:

  IN-SAMPLE : 2023-07-01 .. 2025-06-30   (parameters chosen here only)
  HOLDOUT   : 2025-07-01 .. 2026-11-30   (read once, per configuration)

  Why in-sample starts 2023-07-01 and not 2022-12-01: the optional BTC 200-day
  regime switch needs 1,200 four-hour bars, and the panel starts 2022-12-01.
  2022-12..2023-06 is warm-up for every configuration, so it is excluded from
  every measurement rather than charged to some rows as a flat prefix. The
  in-sample boundary that matters — nothing after 2025-06-30 picks parameters —
  is unchanged.

A 16-month holdout is a WEAK test. A Sharpe of 1.0 over 16 months happens by
luck often enough that clearing this gate is not proof of an edge. The only real
out-of-sample a strategy can have is forward time with real (or paper) money.
This report says so in its verdict rather than implying the holdout settles it.

Protocol
--------
  Universe : 12 USD majors on 4h bars (Coinbase public candles, free, no key).
  Signal   : cross-sectional momentum, rank by close/close[-look] - 1, hold top k.
  Grid     : look 30/60/90/180 bars x k 2/3/5 x rebalance 1/3/7 days,
             x BTC 200-day regime on/off, x 20% vol target on/off = 144 configs.
  Risk     : long only, no leverage, equal weight inside the basket, max 25% of
             equity per position (so k=2 deploys 50%, k=5 deploys 100%). Fills at
             the next bar's open: no look-ahead.
  Costs    : 50 / 75 / 100 bps round trip on every configuration.
  Gate     : positive IS CAGR, positive holdout CAGR, holdout Sharpe >= 0.50,
             >= 30 holdout trades, >= 50% of holdout months profitable, and a
             holdout Sharpe above the deflated-Sharpe threshold for 144 trials.

Every configuration at every cost level is written to results/trial_log.csv.

    python research/momentum_4h.py
"""

from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from daily_scan import MAX_POS_PCT, load_panel, metrics, run_weights, significance  # noqa: E402

OUT = HERE / "results"

IS = ("2023-07-01", "2025-06-30 23:59")
HOLDOUT = ("2025-07-01", "2026-11-30 23:59")

BARS_PER_DAY = 6
BARS_PER_YEAR = 2190            # 6 four-hour bars x 365 days
COST_LEVELS = (50.0, 75.0, 100.0)
BASE_COST = 50.0
VOL_TARGET = 0.20
TREND_BARS = 200                # per-symbol filter, same as the lead
REGIME_BARS = 1200              # BTC above its 200-day (1,200 bar) mean

GRID_LOOK = (30, 60, 90, 180)
GRID_K = (2, 3, 5)
GRID_REBAL_DAYS = (1, 3, 7)

REPORT = OUT / "report_4h_momentum.md"
RESULTS = OUT / "results_4h_momentum.json"
TRIAL_LOG = OUT / "trial_log.csv"


# --------------------------------------------------------------------------- #
# SIGNAL
# --------------------------------------------------------------------------- #

def xs4h_weights(panel: dict, look: int, top_k: int, rebal_bars: int,
                 trend_bars: int = TREND_BARS, regime_bars: int = 0,
                 vol_target: float | None = None) -> pd.DataFrame:
    """Target weights on rebalance bars; NaN means 'no instruction, let it drift'."""
    C = panel["close"]
    score = C / C.shift(look) - 1.0
    elig = panel["liquid"] & C.notna()
    if trend_bars:
        elig &= C > C.rolling(trend_bars, min_periods=trend_bars).mean()
    if regime_bars and "BTC/USD" in C:
        btc = C["BTC/USD"]
        ok = (btc > btc.rolling(regime_bars, min_periods=regime_bars).mean()).to_numpy()
        elig = pd.DataFrame(elig.to_numpy() & ok[:, None],
                            index=C.index, columns=C.columns)

    W = pd.DataFrame(np.nan, index=C.index, columns=C.columns)
    start = max(int(trend_bars or 0), int(look), int(regime_bars or 0))
    for i in range(start, len(C), int(rebal_bars)):
        row = pd.Series(0.0, index=C.columns)
        ranked = score.iloc[i].where(elig.iloc[i]).dropna()
        if not ranked.empty:
            picks = ranked.nlargest(int(top_k)).index
            scale = 1.0
            if vol_target:
                sub = C[picks].iloc[max(0, i - 30): i + 1].pct_change(fill_method=None).dropna()
                if len(sub) > 5:
                    vol = float(sub.mean(axis=1).std(ddof=0) * np.sqrt(BARS_PER_YEAR))
                    if vol > 0:
                        scale = min(1.0, float(vol_target) / vol)
            row[picks] = min(scale / int(top_k), MAX_POS_PCT)
        W.iloc[i] = row
    return W


# --------------------------------------------------------------------------- #
# GRID
# --------------------------------------------------------------------------- #

def candidate_grid() -> list[tuple[str, dict]]:
    out = []
    for look in GRID_LOOK:
        for k in GRID_K:
            for days in GRID_REBAL_DAYS:
                for regime in (False, True):
                    for vol in (False, True):
                        name = f"4h_mom_l{look}_k{k}_r{days}d"
                        if regime:
                            name += "_reg"
                        if vol:
                            name += "_vol"
                        out.append((name, {
                            "look": look, "top_k": k, "rebal_days": days,
                            "rebal_bars": days * BARS_PER_DAY,
                            "regime": regime,
                            "vol_target": VOL_TARGET if vol else None,
                        }))
    return out


def run_config(panel: dict, params: dict, cost_bps: float) -> dict:
    W = xs4h_weights(panel, params["look"], params["top_k"], params["rebal_bars"],
                     regime_bars=REGIME_BARS if params["regime"] else 0,
                     vol_target=params["vol_target"])
    # cost_bps is ROUND TRIP; the engine charges per side.
    return run_weights(panel, W, cost_bps / 2.0)


# --------------------------------------------------------------------------- #
# GATE
# --------------------------------------------------------------------------- #

def gate(is_m: dict, hold: dict, needed_sharpe: float) -> tuple[bool, str]:
    bad = []
    if is_m["cagr"] <= 0:
        bad.append("negative IS CAGR")
    if hold["cagr"] <= 0:
        bad.append("negative holdout CAGR")
    if hold["sharpe"] < 0.50:
        bad.append(f"holdout Sharpe {hold['sharpe']:.2f} < 0.50")
    if hold["trades"] < 30:
        bad.append(f"{hold['trades']} holdout trades < 30")
    if hold["months_pos"] < 50.0:
        bad.append(f"{hold['months_pos']:.1f}% of holdout months profitable < 50%")
    if hold["sharpe"] < needed_sharpe:
        bad.append(f"holdout Sharpe {hold['sharpe']:.2f} < deflated threshold {needed_sharpe:.2f}")
    return (not bad), ("clears every clause" if not bad else "; ".join(bad))


# --------------------------------------------------------------------------- #
# MAIN
# --------------------------------------------------------------------------- #

def main() -> int:
    panel = load_panel("4h_raw", min_bars=500, daily=False)
    cols = panel["columns"]
    idx = panel["index"]
    print(f"4h panel: {len(cols)} pairs {cols}")
    print(f"{len(idx)} bars {idx.min():%Y-%m-%d %H:%M} .. {idx.max():%Y-%m-%d %H:%M}")
    missing = [s for s in cols if panel["close"][s].notna().sum() < len(idx) * 0.5]
    if missing:
        print(f"  WARNING thin history: {missing}")

    grid = candidate_grid()
    n_trials = len(grid)
    hold_years = ((pd.Timestamp(HOLDOUT[1], tz="UTC")
                   - pd.Timestamp(HOLDOUT[0], tz="UTC")).days / 365.25)
    sig_probe = significance(0.0, hold_years, n_trials)
    needed = sig_probe["sharpe_needed_deflated"]
    print(f"{n_trials} configurations x {len(COST_LEVELS)} cost levels; "
          f"holdout {hold_years:.2f} years; deflated Sharpe threshold {needed:.2f}")

    by_cost: dict[float, dict] = {}
    rows: list[dict] = []
    for cost in COST_LEVELS:
        print(f"\n=== {cost:.0f} bps round trip ===", flush=True)
        by_cost[cost] = {}
        for name, params in grid:
            run = run_config(panel, params, cost)
            is_m = metrics(run, *IS, bars_per_year=BARS_PER_YEAR)
            hold = metrics(run, *HOLDOUT, bars_per_year=BARS_PER_YEAR)
            ok, why = gate(is_m, hold, needed)
            by_cost[cost][name] = {"is": is_m, "hold": hold, "params": params,
                                   "gate": ok, "why": why}
            rows.append({
                "candidate": name, "family": "xsec_momentum_4h",
                "params": json.dumps(params, sort_keys=True), "window": "4h",
                "cost_bps_round_trip": cost,
                "is_cagr_pct": round(is_m["cagr"] * 100, 2), "is_sharpe": is_m["sharpe"],
                "oos_cagr_pct": round(hold["cagr"] * 100, 2), "oos_sharpe": hold["sharpe"],
                "oos_trades": hold["trades"],
                "oos_entry_days_pct": hold["entry_days_pct"],
                "gate": "PASS" if ok else "fail",
            })
            print(f"  {name:<26} IS {is_m['cagr']*100:7.2f}% Sh {is_m['sharpe']:5.2f} "
                  f"| HOLD {hold['cagr']*100:7.2f}% Sh {hold['sharpe']:5.2f} "
                  f"DD {hold['max_dd']*100:6.1f}% n={hold['trades']:4d} "
                  f"days+ {hold['entry_days_pct']:5.1f}% | {why[:40]}", flush=True)

    base = by_cost[BASE_COST]
    # Selection: best in-sample Sharpe, one read of the holdout.
    pool = [(n, r) for n, r in base.items() if r["is"]["trades"] >= 20]
    pool = pool or list(base.items())
    best_name, best = max(pool, key=lambda x: x[1]["is"]["sharpe"])
    ranked = sorted(base.items(), key=lambda x: -x[1]["is"]["sharpe"])
    top = [n for n, _ in ranked[:10]]

    passing = [n for n, r in base.items() if r["gate"]]
    verdict = ("PASS" if (best["gate"] and any(1 for _ in passing)) else "FAIL")

    sig = significance(best["hold"]["sharpe"], hold_years, n_trials)
    sig["sharpe_needed_deflated"] = needed

    # Append to the shared trial log, keeping the existing rows.
    new = pd.DataFrame(rows, columns=["candidate", "family", "params", "window",
                                      "cost_bps_round_trip", "is_cagr_pct", "is_sharpe",
                                      "oos_cagr_pct", "oos_sharpe", "oos_trades",
                                      "oos_entry_days_pct", "gate"])
    if TRIAL_LOG.exists():
        old = pd.read_csv(TRIAL_LOG)
        old = old[old.get("window") != "4h"] if "window" in old else old
        new = pd.concat([old, new], ignore_index=True)
    new.to_csv(TRIAL_LOG, index=False)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "universe": cols, "n_assets": len(cols),
        "bars": int(len(idx)), "first_bar": str(idx.min()), "last_bar": str(idx.max()),
        "is_window": IS, "holdout_window": HOLDOUT, "is_note":
            "in-sample measured from 2023-07-01: 2022-12..2023-06 is warm-up for "
            "every configuration (1,200 bars for the 200-day regime filter)",
        "cost_levels": COST_LEVELS, "n_configurations_tried": n_trials,
        "holdout_years": round(hold_years, 3),
        "deflated_sharpe_threshold": needed,
        "selection_rule": "best in-sample Sharpe, IS trades >= 20",
        "gate": ["IS CAGR > 0", "holdout CAGR > 0", "holdout Sharpe >= 0.50",
                 "holdout trades >= 30", "holdout months profitable >= 50%",
                 f"holdout Sharpe >= {needed:.2f} (deflated for {n_trials} trials)"],
        "selected": best_name,
        "selected_params": best["params"],
        "selected_is": best["is"], "selected_holdout": best["hold"],
        "selected_gate": best["gate"], "selected_why": best["why"],
        "significance": sig,
        "passing": passing,
        "verdict": verdict,
        "results": {n: {"params": r["params"], "is": r["is"], "hold": r["hold"],
                        "gate": r["gate"], "why": r["why"]} for n, r in base.items()},
        "results_by_cost": {str(c): {n: {"hold": r["hold"]} for n, r in v.items()}
                            for c, v in by_cost.items()},
    }
    RESULTS.write_text(json.dumps(payload, indent=2, default=str))

    write_report(payload, base, ranked, top, best_name, needed, n_trials)
    print(f"\nWrote {REPORT.name}, {RESULTS.name}, trial_log.csv")
    print(f"VERDICT: {verdict} — selected {best_name}")
    return 0


# --------------------------------------------------------------------------- #
# REPORT
# --------------------------------------------------------------------------- #

def pct(x: float) -> str:
    return f"{x*100:.2f}%"


def money(x: float) -> str:
    return f"{x:+,.2f}"


def write_report(payload, base, ranked, top, best_name, needed, n_trials) -> None:
    L: list[str] = []
    a = L.append
    best = base[best_name]

    a("# 4h cross-sectional momentum on 12 majors — a pre-declared test\n")
    a(f"_Generated {payload['generated_at']}_\n")

    a("- Universe: **12 USD majors** on 4h bars from Coinbase's public candles (free, no key): "
      + ", ".join(f"`{c}`" for c in payload["universe"]) + ".")
    a(f"- History: {payload['bars']:,} four-hour bars, "
      f"{payload['first_bar'][:16]} → {payload['last_bar'][:16]}. This is the entire 4h sample; "
      "there is no earlier 4h history for these pairs.")
    a(f"- In-sample (parameters chosen here only): **{IS[0]} → {IS[1][:10]}**. "
      "2022-12 → 2023-06 is warm-up for every configuration (the 200-day regime filter needs "
      "1,200 bars), so it is excluded from every measurement rather than charged to some rows.")
    a(f"- Holdout (read once per configuration): **{HOLDOUT[0]} → {HOLDOUT[1][:10]}** "
      f"({payload['holdout_years']:.2f} years).")
    a(f"- Costs: **{BASE_COST:.0f} bps round trip** baseline, every configuration re-run at "
      f"{' / '.join(f'{c:.0f}' for c in payload['cost_levels'])} bps.")
    a("- Risk: long only, no leverage, equal weight inside the basket, **max 25% of equity per "
      "position** (so k=2 deploys 50% of equity, k=5 deploys 100%), fills at the next bar's open. "
      "Cross-sectional momentum ranks `close / close[-look] - 1` and holds the top k.\n")

    a(f"**Gate declared before running:** positive in-sample CAGR, positive holdout CAGR, "
      f"holdout Sharpe ≥ 0.50, ≥ 30 holdout trades, ≥ 50% of holdout months profitable, and a "
      f"holdout Sharpe above the deflated-Sharpe threshold for **{n_trials} configurations** "
      f"({needed:.2f}).\n")

    a("## The split is honest but weak — read this before the tables\n")
    a("The 4h lead was discovered *by looking at* 2022-12..2026-11. That window is therefore "
      "burned: it cannot also be the window that validates it. No untouched 4h history exists — "
      "Coinbase 4h candles for these 12 pairs begin 2022-12-01 and that is the whole sample. "
      "Splitting it into in-sample and holdout is the best available defence and it is a **feeble** "
      "one.\n")
    months = int(round(payload["holdout_years"] * 12))
    a(f"A {months}-month holdout is a weak test. A Sharpe of 1.0 over "
      f"{months} months is not rare under pure luck; clearing the gate "
      "below would not be proof of an edge, and failing it is not proof there is none. With "
      f"{n_trials} configurations tried, the deflated-Sharpe clause alone demands a holdout Sharpe "
      f"of {needed:.2f} — over {payload['holdout_years']:.2f} years that is very close to "
      "unreachable by any honest strategy. That is a property of the window, not of the strategy. "
      "**The forward paper period is the only real out-of-sample a strategy can ever have.** "
      "Nothing here settles the question; forward time does.\n")

    a("## Verdict\n")
    if payload["verdict"] == "PASS":
        a(f"**PASS — `{best_name}` cleared every clause.** It is reported, not wired in: the bot "
          "is unchanged and nothing trades on this until the owner decides.\n")
    else:
        a(f"**FAIL — nothing cleared the gate.**\n")
        a(f"The in-sample winner was `{best_name}` "
          f"(IS {pct(best['is']['cagr'])} a year, Sharpe {best['is']['sharpe']:.2f}). Read once on "
          f"the holdout it gave {pct(best['hold']['cagr'])} a year, Sharpe "
          f"{best['hold']['sharpe']:.2f}, max drawdown {pct(best['hold']['max_dd'])}.\n")
        a(f"Why it fails: {best['why']}.\n")
        n_pos = sum(1 for _, r in base.items() if r["hold"]["cagr"] > 0)
        a(f"Across the landscape, **{n_pos} of {len(base)}** configurations were profitable on the "
          f"holdout at {BASE_COST:.0f} bps, and **{len(payload['passing'])}** cleared every clause.\n")

    a("## Selected configuration, in-sample vs holdout\n")
    a("Chosen on in-sample Sharpe only (and ≥ 20 in-sample trades), then read once. "
      "The frequency columns are holdout-only: the share of days on which at least one new "
      "position was opened, and the average number of positions held.\n")
    a("| Config | Params | IS CAGR | IS Sharpe | IS trades | Holdout CAGR | Holdout Sharpe | "
      "Holdout DD | Holdout trades | **% days with entry** | Avg open positions | Holdout months + "
      "| Gate |")
    a("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    p = best["params"]
    a(f"| `{best_name}` | look {p['look']}b, k {p['top_k']}, rebal {p['rebal_days']}d, "
      f"regime {'on' if p['regime'] else 'off'}, vol {'on' if p['vol_target'] else 'off'} "
      f"| {pct(best['is']['cagr'])} | {best['is']['sharpe']:.2f} | {best['is']['trades']} "
      f"| {pct(best['hold']['cagr'])} | {best['hold']['sharpe']:.2f} "
      f"| {pct(best['hold']['max_dd'])} | {best['hold']['trades']} "
      f"| **{best['hold']['entry_days_pct']:.1f}%** | {best['hold']['avg_positions']:.2f} "
      f"| {best['hold']['months_pos']:.1f}% | {'pass' if best['gate'] else 'fail'} |")
    a("")

    a("## Cost stress — the deflated winner and the rest of the top five\n")
    a("If a strategy only works at the cheapest cost assumption, it does not work. "
      f"{BASE_COST:.0f} bps round trip is 20 bps fee + 5 bps slippage per side.\n")
    a("| Config | 50 bps CAGR | 75 bps CAGR | 100 bps CAGR | 50 bps Sharpe | 75 bps Sharpe "
      "| 100 bps Sharpe | Survives 100 bps? |")
    a("|---|---|---|---|---|---|---|---|")
    for nm in top[:5]:
        cells = []
        for c in payload["cost_levels"]:
            h = payload["results_by_cost"][str(c)][nm]["hold"]
            cells.append((h["cagr"], h["sharpe"]))
        surv = "yes" if cells[-1][0] > 0 else "**no**"
        a(f"| `{nm}` | {pct(cells[0][0])} | {pct(cells[1][0])} | {pct(cells[2][0])} "
          f"| {cells[0][1]:.2f} | {cells[1][1]:.2f} | {cells[2][1]:.2f} | {surv} |")
    a("")

    a("## Holdout income view (after costs, 50 bps)\n")
    a("What the top five would have paid per month on a small account. "
      "R/mo assumes R10,000 (~$550) and is shown only because that is the size of account "
      "this is for.\n")
    a("| Config | Avg month | Worst month | Months + | $/mo on $1,000 | R/mo on R10,000 "
      "| Trades/yr |")
    a("|---|---|---|---|---|---|---|")
    for nm in top[:5]:
        h = base[nm]["hold"]
        a(f"| `{nm}` | {h.get('avg_month_pct', 0.0):+.2f}% | {h.get('worst_month_pct', 0.0):+.2f}% "
          f"| {h['months_pos']:.1f}% | {money(h.get('income_usd_1000', 0.0))} "
          f"| {money(h.get('income_zar_10000', 0.0))} | {h['trades_per_year']:.1f} |")
    a("")

    a("## Multiple testing — how many shots were taken\n")
    a(f"**{n_trials} configurations** were run, each at {len(payload['cost_levels'])} cost levels "
      f"({n_trials * len(payload['cost_levels'])} backtests, all in `trial_log.csv` with "
      "`window=4h`). Correcting for that search at the holdout Sharpe of the selected config:\n")
    a("| Measure | Value |")
    a("|---|---|")
    a(f"| Configurations tried | {n_trials} |")
    a(f"| Holdout length | {payload['holdout_years']:.2f} years |")
    a(f"| Observed holdout Sharpe | {best['hold']['sharpe']:.2f} |")
    a(f"| p-value, uncorrected | {payload['significance']['p_value']:.4f} |")
    a(f"| p-value, Bonferroni over {n_trials} trials | {payload['significance']['p_bonferroni']:.4f} |")
    a(f"| Sharpe needed, Bonferroni | {payload['significance']['sharpe_needed_bonferroni']:.2f} |")
    a(f"| **Sharpe needed, deflated for the search** | **{needed:.2f}** |")
    a("")
    a(f"Over {payload['holdout_years']:.2f} years, a Sharpe above ~{needed:.1f} is what chance "
      f"alone would need to be beaten before any claim of skill once {n_trials} strategies were "
      "tried. A holdout Sharpe of 0.8–1.2 over 16 months is not statistically distinguishable "
      "from luck at that trial count.\n")

    a("## Every configuration at 50 bps, ranked by in-sample Sharpe\n")
    a("The full grid: 4 lookbacks × 3 basket sizes × 3 rebalance clocks × regime on/off × "
      "vol target on/off. `_reg` is the BTC 200-day switch, `_vol` the 20% vol target.\n")
    a("| # | Config | Look | k | Rebal | Regime | Vol tgt | IS CAGR | IS Sharpe | Holdout CAGR "
      "| Holdout Sharpe | Holdout DD | Holdout trades | % days entry | Avg pos | Months + | Gate |")
    a("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for i, (nm, r) in enumerate(ranked, 1):
        p = r["params"]
        h = r["hold"]
        a(f"| {i} | `{nm}` | {p['look']} | {p['top_k']} | {p['rebal_days']}d "
          f"| {'on' if p['regime'] else 'off'} | {'on' if p['vol_target'] else 'off'} "
          f"| {pct(r['is']['cagr'])} | {r['is']['sharpe']:.2f} | {pct(h['cagr'])} "
          f"| {h['sharpe']:.2f} | {pct(h['max_dd'])} | {h['trades']} "
          f"| {h['entry_days_pct']:.1f}% | {h['avg_positions']:.2f} | {h['months_pos']:.1f}% "
          f"| {'pass' if r['gate'] else 'fail'} |")
    a("")

    a("## On a phone, in plain words\n")
    if payload["verdict"] == "PASS":
        a(f"I tested the 4-hour idea across {n_trials} versions of it, and the best one passed "
          "every test I set in advance. That is not the same as proof, and I have not touched the "
          "bot.\n")
    else:
        a(f"I tested the 4-hour idea properly. Twelve big coins, checked every four hours, "
          f"{n_trials} different versions of it, with fees on the harsh side. The best version in "
          f"the earlier half of the data made {pct(best['hold']['cagr'])} a year in the later half, "
          f"at a score of {best['hold']['sharpe']:.2f}, with a {pct(best['hold']['max_dd'])} "
          f"drawdown. That is not enough.\n")
        a(f"The problem is not the strategy — it is that I have already used up all the history. "
          f"The idea came from looking at this exact window, so testing it on part of that same "
          f"window is like checking your own homework. Sixteen months is also far too short: a "
          f"good-looking score over sixteen months is usually luck, and with {n_trials} versions "
          f"tried you would need a score of about {needed:.1f} to prove it is not luck. Nothing "
          f"realistic reaches that.\n")
        a(f"So: this is not a yes. It is not a hard no either — it is unproven. The only test that "
          f"can settle it is forward time on paper. If you want to keep it alive, the right move is "
          f"to watch it run in simulation for six to twelve months and look again, not to put money "
          f"in it now.\n")
    a("Nothing in the bot was changed: `bot.py`, `config.json`, the cron, the concurrency and the "
      "secrets are exactly as they were. No live or paper order was placed by this study.\n")

    a("## Reproduce\n")
    a("```")
    a("python research/fetch_daily_breadth.py --tf 4h   # 12-major 4h panel into results/cache")
    a("python research/momentum_4h.py                   # 144 configs x 3 cost levels")
    a("```")
    a("")
    a("The engine is the same one calibrated against `research/rotation.py` for the daily study: "
      "signals are read at a bar's close and filled at the next bar's open, costs are charged per "
      "side on the traded notional, and the metrics are the shared `metrics()` in `daily_scan.py`. "
      "Two deliberate differences from the daily study: no ATR stop and no per-trade risk sizing "
      "(this lane holds a fixed-weight basket, so its risk comes from the 25% position cap), and "
      "the Sharpe annualisation is 2,190 bars a year instead of 365.\n")

    REPORT.write_text("\n".join(L))


if __name__ == "__main__":
    sys.exit(main())
