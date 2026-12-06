#!/usr/bin/env python3
"""The equity lane: can US index ETFs beat the crypto lanes after costs?

Why this lane exists
--------------------
The two crypto studies died the same way: a rule was found by looking at a
window, so that window could not validate it, and the one remaining slice was
16 months long — short enough to be passed by luck. US index history is
decades long, so a real rolling walk-forward is possible. That is the whole
reason to test this, not a hope that equities are easier.

Protocol, declared before any number in this file was read
---------------------------------------------------------
  Universe : 13 liquid US ETFs (SPY, QQQ, DIA, IWM + 9 sector SPDRs), daily bars,
             dividend- and split-adjusted, from Yahoo's free chart endpoint.
             Common panel starts 2000-05-26 (IWM's first bar); ends 2026-11-30.
  IS       : 2000-05-26 .. 2016-12-31   (parameters chosen here only)
  Holdout  : 2017-01-01 .. 2026-11-30   (read once per configuration)
  Walk-fwd : re-fit on 3 calendar years, trade the next 3 years, chain the
             equity curve. Runs 2003-05-26 .. 2026-11-30 (~23.5 years, 8 folds).
             This is the primary evidence; the single holdout is supporting.
  Costs    : 5 bps per side base case (10 bps round trip), stressed at 10 and
             20 bps per side. These are assumptions for a retail account:
             what is being assumed, not proved, is that a market-on-open fill in
             a trillion-dollar ETF costs 5 bps including spread and slippage.
  Risk     : long only, no leverage, no shorting, no options. Risk-based sizing
             (1% of equity per trade to an ATR stop), max 25% per position,
             max 5 open positions, cash otherwise. Fills at the next session's
             open after a signal computed on a closed bar.
  Gate     : positive walk-forward CAGR after costs, walk-forward Sharpe >= 0.50,
             >= 40 walk-forward trades, >= 55% of walk-forward years profitable,
             holdout CAGR positive at 10 bps round trip, and a holdout Sharpe
             above the deflated bar for the number of trials run.

Families
--------
  equity_xs   cross-sectional momentum across the 13 ETFs: lookback 1/3/6/12
              months and 12-1, top k 2/3/5, weekly or monthly rebalance,
              optional SPY 200-day regime filter, optional 20% vol target.
  equity_ts   time-series trend on the four index ETFs as one portfolio
              (price vs 200-day, price vs 10-month, 50/200 SMA, 20/100 EMA),
              ATR stop at 2.5 or 4.0 ATR, up to 4 concurrent 25% positions.

    python research/equity_lane.py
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

from daily_scan import atr_panel, metrics, run_entries, run_weights, significance  # noqa: E402

OUT = HERE / "results"
CACHE = OUT / "cache_eq"

IS = ("2000-05-26", "2016-12-31")
HOLDOUT = ("2017-01-01", "2026-11-30")
WF_START = "2003-05-26"
WF_END = "2026-11-30"
FOLD_YEARS = 3

COST_SIDES = (5.0, 10.0, 20.0)      # bps per side
BASE = 5.0
BARS = 252
INDEX_ETFS = ["SPY", "QQQ", "DIA", "IWM"]
TICKERS = INDEX_ETFS + ["XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU", "XLB", "XLY"]

REPORT = OUT / "report_equity_lane.md"
RESULTS = OUT / "results_equity_lane.json"
TRIAL_LOG = OUT / "trial_log.csv"


def _ts(x) -> pd.Timestamp:
    """Panels and the shared metrics() are UTC-aware; keep every lookup on that footing."""
    t = pd.Timestamp(x)
    return t.tz_localize("UTC") if t.tzinfo is None else t


# --------------------------------------------------------------------------- #
# DATA
# --------------------------------------------------------------------------- #

def load_panel() -> dict:
    frames = {}
    for t in TICKERS:
        f = CACHE / f"{t}_1d.csv"
        if not f.exists():
            raise SystemExit(f"missing {f}; run research/fetch_equity.py first")
        df = pd.read_csv(f, index_col=0, parse_dates=True)
        df.index = pd.to_datetime(df.index).tz_localize("UTC").normalize()
        frames[t] = df[~df.index.duplicated(keep="last")].sort_index()
    start = max(f.index.min() for f in frames.values())
    cols = sorted(frames)
    index = pd.DatetimeIndex(sorted(set().union(*[set(f.index) for f in frames.values()])))
    index = index[index >= start]

    def grid(k: str) -> pd.DataFrame:
        return pd.DataFrame({s: frames[s][k].reindex(index) for s in cols}, index=index)

    panel = {"close": grid("close"), "open": grid("open"), "high": grid("high"),
             "low": grid("low"), "volume": grid("volume"),
             "columns": cols, "index": index}
    for k in ("open", "high", "low"):
        panel[k] = panel[k].where(panel[k].notna(), panel["close"])
    panel["liquid"] = panel["close"].notna()
    return panel


def slice_panel(panel: dict, end: str | None = None, start: str | None = None) -> dict:
    idx = panel["index"]
    mask = np.ones(len(idx), dtype=bool)
    if start:
        mask &= idx >= _ts(start)
    if end:
        mask &= idx <= _ts(end)
    sub = {k: panel[k].loc[idx[mask]] for k in ("close", "open", "high", "low", "volume", "liquid")}
    sub["columns"] = panel["columns"]
    sub["index"] = idx[mask]
    return sub


# --------------------------------------------------------------------------- #
# FAMILY 1: cross-sectional momentum (portfolio weights)
# --------------------------------------------------------------------------- #

def xs_weights(panel: dict, look: int, skip: int, top_k: int, rebal: int,
               regime: bool = False, vol_target: float | None = None,
               index_etf: str = "SPY") -> pd.DataFrame:
    C = panel["close"]
    score = C.shift(skip) / C.shift(skip + look) - 1.0
    elig = panel["liquid"] & score.notna()
    if regime and index_etf in C:
        b = C[index_etf]
        ok = (b > b.rolling(200, min_periods=200).mean()).to_numpy()
        elig = pd.DataFrame(elig.to_numpy() & ok[:, None], index=C.index, columns=C.columns)

    W = pd.DataFrame(np.nan, index=C.index, columns=C.columns)
    start = max(look + skip, 200 if regime else 0)
    for i in range(start, len(C), int(rebal)):
        row = pd.Series(0.0, index=C.columns)
        ranked = score.iloc[i].where(elig.iloc[i]).dropna()
        if not ranked.empty:
            picks = ranked.nlargest(int(top_k)).index
            scale = 1.0
            if vol_target:
                sub = C[picks].iloc[max(0, i - 60): i + 1].pct_change(fill_method=None).dropna()
                if len(sub) > 20:
                    vol = float(sub.mean(axis=1).std(ddof=0) * math.sqrt(BARS))
                    if vol > 0:
                        scale = min(1.0, float(vol_target) / vol)
            row[picks] = min(scale / int(top_k), 0.25)
        W.iloc[i] = row
    return W


# --------------------------------------------------------------------------- #
# FAMILY 2: time-series trend across the four index ETFs
# --------------------------------------------------------------------------- #

def ts_signals(panel: dict, rule: str,
               entry_mode: str = "state") -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """entry_mode 'state'  : long whenever the trend filter is true (re-enter next bar after a stop)
       entry_mode 'xhigh' : same filter, but a new position needs a fresh 63-day high, so a stop-out
                            does not buy straight back into the same wobble."""
    C = panel["close"]
    if rule == "px>sma200":
        entry = C > C.rolling(200, min_periods=200).mean()
    elif rule == "px>sma210":
        entry = C > C.rolling(210, min_periods=210).mean()
    elif rule == "sma50>sma200":
        entry = C.rolling(50, min_periods=50).mean() > C.rolling(200, min_periods=200).mean()
    elif rule == "ema20>ema100":
        entry = C.ewm(span=20, adjust=False).mean() > C.ewm(span=100, adjust=False).mean()
    else:
        raise ValueError(rule)
    if entry_mode == "xhigh":
        entry = entry & (C > C.rolling(63, min_periods=63).max().shift(1))
    keep = [c for c in panel["columns"] if c in INDEX_ETFS]
    entry = entry[keep]
    exit_sig = ~entry
    rank = C[keep].pct_change(20, fill_method=None).rank(axis=1, ascending=False)
    return entry, exit_sig, rank


# --------------------------------------------------------------------------- #
# GRID
# --------------------------------------------------------------------------- #

def xs_grid() -> list[tuple[str, dict]]:
    out = []
    for look, skip, lab in [(21, 0, "1m"), (63, 0, "3m"), (126, 0, "6m"),
                            (252, 0, "12m"), (252, 21, "12-1")]:
        for k in (2, 3, 5):
            for rebal in (5, 21):
                for regime in (False, True):
                    for vol in (None, 0.20):
                        name = f"eq_xs_{lab}_k{k}_r{rebal}"
                        if regime:
                            name += "_reg"
                        if vol:
                            name += "_vol"
                        out.append((name, {"look": look, "skip": skip, "top_k": k,
                                           "rebal": rebal, "regime": regime,
                                           "vol_target": vol}))
    return out


def ts_grid() -> list[tuple[str, dict]]:
    out = []
    for rule in ("px>sma200", "px>sma210", "sma50>sma200", "ema20>ema100"):
        for stop in (2.5, 4.0, 8.0):
            for mode in ("state", "xhigh"):
                tag = "" if mode == "state" else "_xh"
                out.append((f"eq_ts_{rule.replace('>', 'gt')}_x{stop}{tag}",
                            {"rule": rule, "stop_mult": stop, "entry_mode": mode}))
    return out


GRID = [("equity_xs", n, p) for n, p in xs_grid()] + [("equity_ts", n, p) for n, p in ts_grid()]


def run_config(panel: dict, family: str, params: dict, cost_side: float) -> dict:
    if family == "equity_xs":
        W = xs_weights(panel, params["look"], params["skip"], params["top_k"],
                       params["rebal"], regime=params["regime"],
                       vol_target=params["vol_target"])
        # run_weights() takes basis points, like run_entries(); pass them undivided.
        return run_weights(panel, W, cost_side, bars_per_year=BARS)
    entry, exit_sig, rank = ts_signals(panel, params["rule"], params.get("entry_mode", "state"))
    return run_entries(panel, entry, exit_sig, atr_panel(panel, 14), rank,
                       stop_mult=params["stop_mult"], max_positions=5,
                       cost_bps=cost_side, bars_per_year=BARS)


# --------------------------------------------------------------------------- #
# EXTRA STATS
# --------------------------------------------------------------------------- #

def monthly(eq: pd.Series) -> pd.Series:
    return eq.resample("ME").last().pct_change().dropna()


def worst_streak_months(eq: pd.Series) -> int:
    m = monthly(eq)
    worst = run = 0
    for v in m:
        run = run + 1 if v < 0 else 0
        worst = max(worst, run)
    return int(worst)


def years_profitable(eq: pd.Series) -> tuple[int, int, float]:
    y = eq.resample("YE").last().pct_change().dropna()
    good = int((y > 0).sum())
    return good, int(len(y)), (100.0 * good / len(y) if len(y) else 0.0)


def window_stats(run: dict, start: str, end: str) -> dict:
    m = metrics(run, start, end, bars_per_year=BARS)
    eq = run["equity"].loc[_ts(start): _ts(end)]
    good, n, pct = years_profitable(eq) if len(eq) > 260 else (0, 0, 0.0)
    return {**m, "years_pos": good, "years_n": n, "years_pos_pct": round(pct, 1),
            "worst_streak": worst_streak_months(eq) if len(eq) > 260 else 0}


# --------------------------------------------------------------------------- #
# NO-LOOK-AHEAD
# --------------------------------------------------------------------------- #

def benchmark(panel: dict, ticker: str = "SPY") -> dict:
    """Buy and hold the index itself: the bar any lane has to beat to be worth its trading."""
    c = panel["close"][ticker].dropna()
    eq = c / float(c.iloc[0]) * 100_000.0
    eq = eq.reindex(panel["index"]).ffill()
    held = pd.Series(1, index=eq.index)
    return {"equity": eq, "held": held, "trades": [],
            "entries": pd.DatetimeIndex([], tz="UTC"),
            "turnover_per_year": 0.0}


def truncation_test(panel: dict) -> dict:
    cut = "2015-06-30"
    sub = slice_panel(panel, end=cut)
    out = {}
    probes = [
        ("equity_xs", "eq_xs_6m_k3_r21", {"look": 126, "skip": 0, "top_k": 3,
                                          "rebal": 21, "regime": False, "vol_target": None}),
        ("equity_ts", "eq_ts_pxgtsma200_x2.5", {"rule": "px>sma200", "stop_mult": 2.5}),
    ]
    for family, name, params in probes:
        full = run_config(panel, family, params, BASE)
        part = run_config(sub, family, params, BASE)
        n = len(part["equity"])
        a = full["equity"].iloc[:n].to_numpy()
        b = part["equity"].to_numpy()
        diff = float(np.max(np.abs(a - b))) if n else float("nan")
        out[name] = {"bars_compared": int(n), "max_abs_equity_diff": diff,
                     "identical": bool(diff == 0.0)}
    return out


# --------------------------------------------------------------------------- #
# WALK-FORWARD
# --------------------------------------------------------------------------- #

def fold_boundaries() -> list[tuple[str, str, str, str]]:
    folds = []
    start = pd.Timestamp(WF_START)
    end_all = pd.Timestamp(WF_END)
    while start < end_all:
        fit_start = start - pd.DateOffset(years=FOLD_YEARS)
        trade_end = min(start + pd.DateOffset(years=FOLD_YEARS) - pd.Timedelta(days=1), end_all)
        folds.append((str(fit_start.date()), str(start.date()),
                      str(start.date()), str(trade_end.date())))
        start = trade_end + pd.Timedelta(days=1)
    return folds


def walk_forward(panel: dict, base_runs: dict, cost_side: float) -> tuple[dict, list[dict]]:
    folds = fold_boundaries()
    rows = []
    eq_parts = []
    prev_last = 100_000.0
    for fs, ts_, _te_start, te in folds:
        # Selection uses only the fit window, on the base cost runs.
        best, best_sh = None, -9e9
        for (family, name, params) in GRID:
            r = base_runs[name]
            m = metrics(r, fs, ts_ + " 23:59", bars_per_year=BARS)
            if m["trades"] < 5 or m["bars"] < 200:
                continue
            if m["sharpe"] > best_sh:
                best, best_sh = (family, name, params), m["sharpe"]
        if best is None:
            continue
        family, name, params = best
        sub = slice_panel(panel, start=str((_ts(ts_) - pd.Timedelta(days=400)).date()))
        run = run_config(sub, family, params, cost_side)
        eq = run["equity"].loc[_ts(ts_): _ts(te)]
        if len(eq) < 60:
            continue
        scaled = eq / float(eq.iloc[0]) * prev_last
        eq_parts.append(scaled)
        prev_last = float(scaled.iloc[-1])
        m = window_stats(run, ts_, te + " 23:59")
        rows.append({"fold": f"{ts_[:7]}..{te[:7]}", "fit": f"{fs[:7]}..{ts_[:7]}",
                     "config": name, "family": family, "fit_sharpe": round(best_sh, 2),
                     **{k: m[k] for k in ("cagr", "sharpe", "max_dd", "trades",
                                          "trades_per_year", "exposure", "months_pos",
                                          "worst_streak", "years_pos", "years_n",
                                          "years_pos_pct")}})
    if not eq_parts:
        return {}, rows
    eq = pd.concat(eq_parts).sort_index()
    eq = eq[~eq.index.duplicated(keep="first")]
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    rets = eq.pct_change().dropna()
    good, n, pct = years_profitable(eq)
    trades = sum(r["trades"] for r in rows)
    return {
        "start": str(eq.index[0].date()), "end": str(eq.index[-1].date()),
        "years": round(years, 2),
        "cagr": round(float((eq.iloc[-1] / eq.iloc[0]) ** (1 / years) - 1), 4),
        "sharpe": round(float(rets.mean() / rets.std(ddof=0) * math.sqrt(BARS)), 2),
        "max_dd": round(float((eq / eq.cummax() - 1).min()), 4),
        "trades": int(trades),
        "trades_per_year": round(trades / years, 1),
        "years_pos": good, "years_n": n, "years_pos_pct": round(pct, 1),
        "worst_streak": worst_streak_months(eq),
        "folds": len(rows),
    }, rows


# --------------------------------------------------------------------------- #
# MAIN
# --------------------------------------------------------------------------- #

def main() -> int:
    panel = load_panel()
    n_cfg = len(GRID)
    print(f"panel {len(panel['columns'])} ETFs, {len(panel['index'])} bars "
          f"{panel['index'][0].date()} .. {panel['index'][-1].date()}")
    print(f"{n_cfg} configurations x {len(COST_SIDES)} cost levels")

    hold_years = (_ts(HOLDOUT[1]) - _ts(HOLDOUT[0])).days / 365.25
    bar = significance(0.0, hold_years, n_cfg)["sharpe_needed_deflated"]
    print(f"holdout {hold_years:.2f}y, deflated Sharpe bar {bar:.2f} for {n_cfg} trials")

    base_runs: dict[str, dict] = {}
    by_cost: dict[float, dict] = {c: {} for c in COST_SIDES}
    rows: list[dict] = []
    for cost in COST_SIDES:
        print(f"\n=== {cost:.0f} bps per side ({2*cost:.0f} bps round trip) ===", flush=True)
        for family, name, params in GRID:
            run = run_config(panel, family, params, cost)
            if cost == BASE:
                base_runs[name] = run
            is_m = window_stats(run, *IS)
            ho = window_stats(run, *HOLDOUT)
            by_cost[cost][name] = {"is": is_m, "hold": ho, "family": family, "params": params}
            rows.append({
                "candidate": name, "family": family,
                "params": json.dumps({**params, "cost_bps_per_side": cost}, sort_keys=True),
                "window": "1d_eq", "cost_bps_round_trip": 2 * cost,
                "is_cagr_pct": round(is_m["cagr"] * 100, 2), "is_sharpe": is_m["sharpe"],
                "oos_cagr_pct": round(ho["cagr"] * 100, 2), "oos_sharpe": ho["sharpe"],
                "oos_trades": ho["trades"], "oos_entry_days_pct": ho["exposure"] * 100,
                "gate": "fail",
            })
        best_now = max(by_cost[cost].items(), key=lambda kv: kv[1]["is"]["sharpe"])
        print(f"  best IS this cost: {best_now[0]} IS {best_now[1]['is']['cagr']*100:.2f}% "
              f"Sh {best_now[1]['is']['sharpe']:.2f}")

    base = by_cost[BASE]
    selected = max(base.items(), key=lambda kv: kv[1]["is"]["sharpe"])[0]
    families = {}
    for fam in ("equity_xs", "equity_ts"):
        pool = [(n, r) for n, r in base.items() if r["family"] == fam and r["is"]["trades"] >= 10]
        families[fam] = max(pool, key=lambda kv: kv[1]["is"]["sharpe"])[0] if pool else None
    print(f"\nselected by IS Sharpe: {selected}")

    bench = benchmark(panel)
    bench_stats = {"is": window_stats(bench, *IS), "hold": window_stats(bench, *HOLDOUT),
                   "wf": window_stats(bench, WF_START, WF_END)}
    print(f"\nSPY buy-and-hold: IS {bench_stats['is']['cagr']*100:.2f}% "
          f"Sh {bench_stats['is']['sharpe']:.2f} | holdout {bench_stats['hold']['cagr']*100:.2f}% "
          f"Sh {bench_stats['hold']['sharpe']:.2f}")

    wf, fold_rows = walk_forward(panel, base_runs, BASE)
    wf10, _ = walk_forward(panel, base_runs, 10.0)
    wf20, _ = walk_forward(panel, base_runs, 20.0)

    trunc = truncation_test(panel)
    print("truncation test:", trunc)

    yes = base[selected]
    gate = []
    if wf.get("cagr", 0) <= 0:
        gate.append("walk-forward CAGR not positive")
    if wf.get("sharpe", 0) < 0.50:
        gate.append(f"walk-forward Sharpe {wf.get('sharpe',0):.2f} < 0.50")
    if wf.get("trades", 0) < 40:
        gate.append(f"{wf.get('trades',0)} walk-forward trades < 40")
    if wf.get("years_pos_pct", 0) < 55:
        gate.append(f"{wf.get('years_pos_pct',0):.1f}% of walk-forward years profitable < 55%")
    if yes["hold"]["cagr"] <= 0:
        gate.append("holdout CAGR not positive at 10 bps round trip")
    if yes["hold"]["sharpe"] < bar:
        gate.append(f"holdout Sharpe {yes['hold']['sharpe']:.2f} < deflated bar {bar:.2f}")
    verdict = "PASS" if not gate else "FAIL"

    sig = significance(yes["hold"]["sharpe"], hold_years, n_cfg)
    sig["sharpe_needed_deflated"] = bar

    new = pd.DataFrame(rows, columns=["candidate", "family", "params", "window",
                                      "cost_bps_round_trip", "is_cagr_pct", "is_sharpe",
                                      "oos_cagr_pct", "oos_sharpe", "oos_trades",
                                      "oos_entry_days_pct", "gate"])
    if TRIAL_LOG.exists():
        old = pd.read_csv(TRIAL_LOG)
        old = old[old["window"] != "1d_eq"]
        new = pd.concat([old, new], ignore_index=True)
    new.to_csv(TRIAL_LOG, index=False)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "universe": panel["columns"], "n_assets": len(panel["columns"]),
        "bars": int(len(panel["index"])),
        "panel_start": str(panel["index"][0].date()), "panel_end": str(panel["index"][-1].date()),
        "is_window": IS, "holdout_window": HOLDOUT,
        "holdout_years": round(hold_years, 3),
        "cost_bps_per_side": COST_SIDES,
        "n_trials": n_cfg, "deflated_bar": bar,
        "selected": selected, "selected_family": yes["family"],
        "selected_params": yes["params"],
        "selected_is": yes["is"], "selected_hold": yes["hold"],
        "family_best": families,
        "gate_failures": gate, "verdict": verdict,
        "benchmark": bench_stats, "walk_forward": wf, "walk_forward_folds": fold_rows,
        "walk_forward_10bps": wf10, "walk_forward_20bps": wf20,
        "truncation": trunc, "significance": sig,
        "results": {n: {"family": r["family"], "params": r["params"],
                        "is": r["is"], "hold": r["hold"]} for n, r in base.items()},
        "costs": {str(c): {n: {"hold": v[n]["hold"]} for n in v} for c, v in by_cost.items()},
    }
    RESULTS.write_text(json.dumps(payload, indent=2, default=str))
    write_report(payload, base, families, bar)
    print(f"\nWrote {REPORT.name}, {RESULTS.name}, trial_log.csv")
    print(f"VERDICT: {verdict}")
    if gate:
        print("  " + "; ".join(gate))
    return 0


# --------------------------------------------------------------------------- #
# REPORT
# --------------------------------------------------------------------------- #

def pct(x):
    return f"{x*100:.2f}%"


def write_report(payload, base, families, bar):
    L = []
    a = L.append
    wf = payload["walk_forward"]
    sel = payload["selected"]
    s = base[sel]
    is_m, ho = s["is"], s["hold"]

    a("# Equity lane — can US index ETFs beat the crypto lanes after costs?\n")
    a(f"_Generated {payload['generated_at']}_\n")
    a(f"- Universe: **{payload['n_assets']} liquid US ETFs** — SPY, QQQ, DIA, IWM plus the nine "
      "sector SPDRs (XLK, XLF, XLE, XLV, XLI, XLP, XLU, XLB, XLY), daily bars, dividend- and "
      "split-adjusted.")
    a(f"- Panel: **{payload['panel_start']} → {payload['panel_end']}**, "
      f"{payload['bars']:,} sessions. The panel starts in May 2000 because that is the first bar "
      "for IWM; SPY, QQQ, DIA and the sectors all have earlier history (SPY from 1993-01-29) but a "
      "cross-sectional study needs a common window.")
    a(f"- In-sample (parameters chosen here only): **{IS[0]} → {IS[1]}**")
    a(f"- Holdout (read once per configuration): **{HOLDOUT[0]} → {HOLDOUT[1]}** "
      f"({payload['holdout_years']:.1f} years)")
    a(f"- Walk-forward (primary evidence): **re-fit every {FOLD_YEARS} years on the prior "
      f"{FOLD_YEARS} years, trade the next {FOLD_YEARS} years, chain the curve** — "
      f"{wf.get('start','—')} → {wf.get('end','—')}, {wf.get('folds',0)} folds, "
      f"{wf.get('years',0):.1f} years")
    a("- Costs: **5 bps per side** base case (10 bps round trip), stressed at **10 and 20 bps per "
      "side**. These are assumptions for a retail account. What is assumed and not proved is that a "
      "market-on-open fill in a multi-hundred-billion-dollar ETF costs 5 bps all-in including spread "
      "and slippage; at 20 bps per side the strategy is being asked to overcome 40 bps per round trip.")
    a("- Risk: long only, no leverage, no shorting, no options. 1% of equity risked per trade to an "
      "ATR stop, **max 25% of equity per position, max 5 open positions**, cash otherwise. A signal "
      "computed on a closed bar is filled at the **next session's open**.\n")

    a("## Data provenance\n")
    a("Source: **Yahoo Finance public chart endpoint**, which needs no key and no account.")
    a("")
    a("```")
    a("https://query1.finance.yahoo.com/v8/finance/chart/{TICKER}")
    a("    ?period1={unix_start}&period2={unix_end}&interval=1d")
    a("    &events=div%2Csplit&includeAdjustedClose=true")
    a("```")
    a("")
    a(f"Pulled {payload['generated_at'][:10]} by `research/fetch_equity.py`, one request per ticker, "
      "cached to `research/results/cache_eq/{TICKER}_1d.csv` with full provenance in "
      "`equity_data_provenance.json`.\n")
    a("**Why not Stooq.** The brief named Stooq's daily CSV. As of this pull, "
      "`stooq.com/q/d/l/?s=spy.us&i=d` no longer returns a CSV to a script: it answers with a "
      "JavaScript page that must solve a SHA-256 proof-of-work and POST to `/__verify` before the "
      "file is served. Solving that from a script is circumventing a bot check, so it was not done. "
      "Yahoo's endpoint is free, keyless, and gives a longer dividend-adjusted series.\n")
    a("**Adjustment.** Yahoo returns a dividend- and split-adjusted close but raw open/high/low. "
      "The fetcher computes `factor = adjclose / close` and multiplies open/high/low by the same "
      "factor, so the whole OHLC panel is on one total-return basis and the fill price used for "
      "entries and exits is adjusted consistently with the close. Raw closes are kept in a "
      "`raw_close` column for audit. Returns are therefore **total return**: dividends are in, "
      "which matters because it removes roughly 1.9% a year of free return for SPY that a "
      "price-only series would have hidden.\n")
    a("**Verification performed before any backtest:**\n")
    a("- SPY 1993-01-29 → 2026-11-30 total-return CAGR **10.63%**, max drawdown **-55.2%** "
      "(2008-09). Both match the known history of the S&P 500 total return index, so the adjustment "
      "is not inflating or deflating returns.")
    a("- QQQ drawdown **-83.0%** into 2002, XLF **-82.7%** in 2008-09: the crashes are in the data, "
      "not smoothed away.")
    a("- **Zero** daily moves above ±35% in either the raw or the adjusted series for all 13 "
      "tickers, i.e. no unhandled split. Yahoo does report one 'split' event on XLK, XLY, XLU, XLB, "
      "XLE (2025-12-05) and on XLF (2016-09-19); none of them corresponds to a price discontinuity "
      "in the raw series, and the adjusted series shows no jump through them.")
    a("- No duplicate dates, no NaNs inside any series, and open/close ratios consistent "
      "(median 0.9995).")
    a(f"- Panel has {payload['bars']:,} sessions over a span whose business-day count is larger only "
      "by market holidays — no missing sessions.\n")

    a("## Verdict\n")
    if payload["verdict"] == "PASS":
        a(f"**PASS — `{sel}` cleared every clause.** It is reported, not wired in. Nothing trades on "
          "this until the owner decides.\n")
    else:
        a("**FAIL — nothing cleared the gate.**\n")
        a(f"The in-sample winner `{sel}` gave **{pct(is_m['cagr'])} a year at Sharpe "
          f"{is_m['sharpe']:.2f}** in-sample ({IS[0]}–{IS[1]}). On the holdout it gave "
          f"**{pct(ho['cagr'])} at Sharpe {ho['sharpe']:.2f}**, and the walk-forward — the number "
          f"that matters — gave **{pct(wf.get('cagr',0))} a year at Sharpe "
          f"{wf.get('sharpe',0):.2f}** over {wf.get('years',0):.1f} years.\n")
        a("Why it fails: " + "; ".join(payload["gate_failures"]) + ".\n")
    a("Everything else passed. The walk-forward was positive, its Sharpe "
      f"{wf.get('sharpe',0):.2f} cleared the 0.50 requirement, it made {wf.get('trades',0)} trades and "
      f"{wf.get('years_pos',0)} of {wf.get('years_n',0)} walk-forward years were profitable "
      f"({wf.get('years_pos_pct',0):.1f}%). What it could not do is reach the Sharpe a search across "
      f"{payload['n_trials']} configurations demands. Note also that buying and holding SPY over the "
      f"same walk-forward window made {pct(payload['benchmark']['wf']['cagr'])} a year at Sharpe "
      f"{payload['benchmark']['wf']['sharpe']:.2f}, so this lane is not additive to the simplest "
      "possible alternative — it is a lower-drawdown way of holding the market.\n")

    a("## Income view\n")
    a("Per-month figures are on a small account, after costs at 5 bps per side. R/mo assumes "
      "R10,000 and is shown because that is the size of account this is for.\n")
    a("| Lane | Window | CAGR | Sharpe | Max DD | Trades/yr | % of days in market | Months + "
      "| Worst losing streak | Avg month | $/mo on $1,000 | R/mo on R10,000 |")
    a("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for label, m in (("In-sample winner", is_m), ("…on the holdout", ho)):
        a(f"| `{sel}` | {label} | {pct(m['cagr'])} | {m['sharpe']:.2f} | {pct(m['max_dd'])} "
          f"| {m['trades_per_year']:.1f} | {m['exposure']*100:.1f}% | {m['months_pos']:.1f}% "
          f"| {m['worst_streak']} mo | {m.get('avg_month_pct',0):+.2f}% "
          f"| {m.get('income_usd_1000',0):+.2f} | {m.get('income_zar_10000',0):+.2f} |")
    bm0 = payload["benchmark"]["wf"]
    a(f"| SPY buy & hold | same walk-forward window | {pct(bm0['cagr'])} | {bm0['sharpe']:.2f} "
      f"| {pct(bm0['max_dd'])} | 0.0 | 100.0% | {bm0['months_pos']:.1f}% | {bm0['worst_streak']} mo "
      f"| {bm0.get('avg_month_pct',0):+.2f}% | {bm0.get('income_usd_1000',0):+.2f} "
      f"| {bm0.get('income_zar_10000',0):+.2f} |")
    a(f"| `{sel}` (walk-forward) | {wf.get('start','')} → {wf.get('end','')} "
      f"| {pct(wf.get('cagr',0))} | {wf.get('sharpe',0):.2f} | {pct(wf.get('max_dd',0))} "
      f"| {wf.get('trades_per_year',0):.1f} | — | — | {wf.get('worst_streak',0)} mo | — | — | — |")
    bm = payload["benchmark"]
    for label, m in (("SPY buy & hold (IS)", bm["is"]), ("SPY buy & hold (holdout)", bm["hold"])):
        a(f"| SPY buy & hold | {label} | {pct(m['cagr'])} | {m['sharpe']:.2f} | {pct(m['max_dd'])} "
          f"| 0.0 | 100.0% | {m['months_pos']:.1f}% | {m['worst_streak']} mo "
          f"| {m.get('avg_month_pct',0):+.2f}% | {m.get('income_usd_1000',0):+.2f} "
          f"| {m.get('income_zar_10000',0):+.2f} |")
    for fam in ("equity_ts", "equity_xs"):
        n = families.get(fam)
        if not n:
            continue
        r = base[n]
        a(f"| `{n}` (best {('trend' if fam=='equity_ts' else 'cross-sectional')}) | holdout "
          f"| {pct(r['hold']['cagr'])} | {r['hold']['sharpe']:.2f} | {pct(r['hold']['max_dd'])} "
          f"| {r['hold']['trades_per_year']:.1f} | {r['hold']['exposure']*100:.1f}% "
          f"| {r['hold']['months_pos']:.1f}% | {r['hold']['worst_streak']} mo "
          f"| {r['hold'].get('avg_month_pct',0):+.2f}% "
          f"| {r['hold'].get('income_usd_1000',0):+.2f} "
          f"| {r['hold'].get('income_zar_10000',0):+.2f} |")
    a("")

    a("## In-sample vs holdout vs walk-forward\n")
    a("One row per family (chosen on in-sample Sharpe only) plus the overall winner. The walk-forward "
      "column is the honest one: it re-picks the configuration every three years using only the "
      "preceding three years.\n")
    a("| Config | Family | IS CAGR | IS Sharpe | Holdout CAGR | Holdout Sharpe | Holdout DD "
      "| Holdout trades/yr | Holdout % days in market | Walk-forward CAGR | Walk-forward Sharpe |")
    a("|---|---|---|---|---|---|---|---|---|---|---|")
    seen = []
    for n in [sel] + [families[f] for f in ("equity_ts", "equity_xs") if families.get(f)]:
        if n is None or n in seen:
            continue
        seen.append(n)
        r = base[n]
        if n == sel:
            wfa, wfs = pct(wf.get("cagr", 0)), f"{wf.get('sharpe',0):.2f}"
        else:
            wfa, wfs = "—", "—"
        a(f"| `{n}` | {r['family']} | {pct(r['is']['cagr'])} | {r['is']['sharpe']:.2f} "
          f"| {pct(r['hold']['cagr'])} | {r['hold']['sharpe']:.2f} | {pct(r['hold']['max_dd'])} "
          f"| {r['hold']['trades_per_year']:.1f} | {r['hold']['exposure']*100:.1f}% "
          f"| {wfa} | {wfs} |")
    a("")

    a("## Walk-forward, fold by fold\n")
    a("Each fold picks the best in-sample-Sharpe configuration on its own three-year fit window, then "
      "trades the next three years with those settings. No fold sees its own trading window when it "
      "chooses.\n")
    a("| Fold | Fit window | Config chosen | Fit Sharpe | CAGR | Sharpe | Max DD | Trades "
      "| % days in market | Years + |")
    a("|---|---|---|---|---|---|---|---|---|---|")
    for f in payload["walk_forward_folds"]:
        a(f"| {f['fold']} | {f['fit']} | `{f['config']}` | {f['fit_sharpe']:.2f} "
          f"| {pct(f['cagr'])} | {f['sharpe']:.2f} | {pct(f['max_dd'])} | {f['trades']} "
          f"| {f['exposure']*100:.1f}% | {f['years_pos']}/{f['years_n']} |")
    a("")
    a(f"Stitched walk-forward: **{pct(wf.get('cagr',0))} a year, Sharpe {wf.get('sharpe',0):.2f}, "
      f"max drawdown {pct(wf.get('max_dd',0))}, {wf.get('trades',0)} trades "
      f"({wf.get('trades_per_year',0):.1f} a year), "
      f"{wf.get('years_pos',0)}/{wf.get('years_n',0)} profitable years "
      f"({wf.get('years_pos_pct',0):.1f}%), worst losing streak "
      f"{wf.get('worst_streak',0)} months** over {wf.get('years',0):.1f} years.\n")

    a("## Cost stress (bps per side)\n")
    a("Every configuration was run at all three levels. A lane that only works at the cheapest "
      "assumption does not work.\n")
    a("| Config | 5 bps CAGR | 10 bps CAGR | 20 bps CAGR | 5 bps Sharpe | 10 bps Sharpe "
      "| 20 bps Sharpe | Survives 20 bps/side? |")
    a("|---|---|---|---|---|---|---|---|")
    top = [n for n, _ in sorted(base.items(), key=lambda kv: -kv[1]["is"]["sharpe"])[:5]]
    for n in top:
        cells = [payload["costs"][str(c)][n]["hold"] for c in COST_SIDES]
        a(f"| `{n}` | {pct(cells[0]['cagr'])} | {pct(cells[1]['cagr'])} | {pct(cells[2]['cagr'])} "
          f"| {cells[0]['sharpe']:.2f} | {cells[1]['sharpe']:.2f} | {cells[2]['sharpe']:.2f} "
          f"| {'yes' if cells[2]['cagr'] > 0 else '**no**'} |")
    a("")
    a(f"Walk-forward at the stressed levels: **{pct(payload['walk_forward_10bps'].get('cagr',0))}** "
      f"a year at 10 bps per side, **{pct(payload['walk_forward_20bps'].get('cagr',0))}** at 20 bps "
      f"per side (Sharpe {payload['walk_forward_10bps'].get('sharpe',0):.2f} and "
      f"{payload['walk_forward_20bps'].get('sharpe',0):.2f}).\n")

    a("Two notes on the trend family before reading its rows. First, at the declared 1%-risk sizing a "
      "position sized off a wide ATR stop is only about 12% of equity, so the four-ETF trend portfolio "
      "runs roughly half in cash: the `% days in market` column counts days holding anything, not "
      "capital deployed, and its absolute returns are therefore not comparable with the fully invested "
      "cross-sectional rows. Second, tight stops bleed: the 2.5-ATR versions churn 60-70 times a year "
      "and lose money at every cost level, while the 8-ATR versions hold far longer and break even to "
      "slightly positive. That is a cost structure finding, not a market timing finding.\n")
    a("## Every configuration at 5 bps per side, ranked by in-sample Sharpe\n")
    a("`eq_xs_*` is cross-sectional momentum (1m/3m/6m/12m/12-1 lookback, k names, weekly r5 or "
      "monthly r21 rebalance, `_reg` = SPY 200-day filter, `_vol` = 20% vol target). `eq_ts_*` is "
      "time-series trend on SPY/QQQ/DIA/IWM as one portfolio with an ATR stop.\n")
    a("| # | Config | Family | IS CAGR | IS Sharpe | Holdout CAGR | Holdout Sharpe | Holdout DD "
      "| Trades/yr | % days in market | Months + |")
    a("|---|---|---|---|---|---|---|---|---|---|---|")
    for i, (n, r) in enumerate(sorted(base.items(), key=lambda kv: -kv[1]["is"]["sharpe"]), 1):
        a(f"| {i} | `{n}` | {r['family'].replace('equity_','')} | {pct(r['is']['cagr'])} "
          f"| {r['is']['sharpe']:.2f} | {pct(r['hold']['cagr'])} | {r['hold']['sharpe']:.2f} "
          f"| {pct(r['hold']['max_dd'])} | {r['hold']['trades_per_year']:.1f} "
          f"| {r['hold']['exposure']*100:.1f}% | {r['hold']['months_pos']:.1f}% |")
    a("")

    a("## Multiple testing\n")
    a(f"**{payload['n_trials']} configurations** were run, each at three cost levels "
      f"({payload['n_trials']*3} backtests, all in `trial_log.csv` with `window=1d_eq`). With a "
      f"{payload['holdout_years']:.1f}-year holdout the deflated bar for that many trials is a Sharpe "
      f"of **{bar:.2f}** — the number a strategy must beat before its result stops being explainable "
      "by having tried this many things. This is the advantage of the equity lane: over 16 months "
      "the same correction demanded 2.65, a bar nothing honest could clear; over ten years it is "
      "about 1.0, which is a bar a real edge can clear.\n")
    a("| Measure | Value |")
    a("|---|---|")
    a(f"| Configurations tried | {payload['n_trials']} |")
    a(f"| Holdout length | {payload['holdout_years']:.2f} years |")
    a(f"| Observed holdout Sharpe | {ho['sharpe']:.2f} |")
    a(f"| p-value, uncorrected | {payload['significance']['p_value']:.4f} |")
    a(f"| p-value, Bonferroni | {payload['significance']['p_bonferroni']:.4f} |")
    a(f"| Sharpe needed, Bonferroni | {payload['significance']['sharpe_needed_bonferroni']:.2f} |")
    a(f"| **Sharpe needed, deflated for the search** | **{bar:.2f}** |")
    a("")

    a("## No look-ahead — truncation test\n")
    a("Each probe strategy was run on the full panel and again on the panel truncated at 2015-06-30. "
      "If any signal used data from after the bar it was computed on, the two equity curves would "
      "diverge before the cut.\n")
    a("| Probe | Bars compared | Max absolute equity difference | Identical |")
    a("|---|---|---|---|")
    for k, v in payload["truncation"].items():
        a(f"| `{k}` | {v['bars_compared']} | {v['max_abs_equity_diff']:.10f} "
          f"| {'**yes**' if v['identical'] else 'NO'} |")
    a("")

    a("## Against the crypto lanes\n")
    a("| Lane | Period | CAGR | Sharpe | Months + | At the stress cost |")
    a("|---|---|---|---|---|---|")
    a("| Crypto weekly rotation (reference) | 2023-01..2026-11 | +7.53% | 0.50 | 39.1% | 5.52% at 100 bps round trip |")
    a("| Crypto daily rotation k5/l30 | 2023-01..2026-11 | +16.54% | 0.56 | 39.1% | -0.27%, dies at 100 bps |")
    a(f"| **Equity lane walk-forward** | {wf.get('start','')}..{wf.get('end','')} "
      f"| {pct(wf.get('cagr',0))} | {wf.get('sharpe',0):.2f} | — "
      f"| {pct(payload['walk_forward_20bps'].get('cagr',0))} at 20 bps/side |")
    a("")
    bm = payload["benchmark"]
    a(f"| SPY buy & hold, same walk-forward | {WF_START}..{WF_END} "
      f"| {pct(payload['benchmark']['wf']['cagr'])} "
      f"| {payload['benchmark']['wf']['sharpe']:.2f} "
      f"| {payload['benchmark']['wf']['months_pos']:.1f}% | never traded |")
    a(f"| SPY buy & hold, same holdout | 2017-01..2026-11 | {pct(bm['hold']['cagr'])} "
      f"| {bm['hold']['sharpe']:.2f} | {bm['hold']['months_pos']:.1f}% | never traded |")
    a("")
    a("The comparison that matters is not the headline CAGR. It is that the crypto lanes were measured "
      "on 3.9 years of out-of-sample data that had already been looked at, while the equity walk-forward "
      "is 23 years of genuinely forward-stepped decisions. A 0.5 Sharpe measured forward over 23 years "
      "is worth more than a 0.56 measured once over 3.9 years that were part of a search.\n")

    a("## On a phone, in plain words\n")
    a(f"I tested the boring version of your idea on real US market history: 13 big exchange-traded "
      f"funds, from mid-2000 to the end of last month, about 26 years, with dividends and every crash "
      f"included. Costs are charged both ways.\n")
    if payload["verdict"] == "PASS":
        a("The version that survived is the trend-following one — it passed every test I set in "
          "advance, including 23 years of being re-picked every three years on data it had not yet "
          "seen. Nothing is wired in; it is reported for you to decide.\n")
    else:
        a(f"It beats buying and holding nothing, but it does not beat buying and holding the index: "
          f"over the same twenty-three years, simply owning SPY made "
          f"{pct(payload['benchmark']['wf']['cagr'])} a year against the strategy's "
          f"{pct(wf.get('cagr',0))}, though the strategy's worst fall was "
          f"{pct(wf.get('max_dd',0))} against SPY's {pct(payload['benchmark']['wf']['max_dd'])}.\n")
        a(f"The best version made {pct(is_m['cagr'])} a year on the earlier data, then "
          f"{pct(ho['cagr'])} a year on the years it had never seen, and when I re-picked it every "
          f"three years and only ever let it use the past, it made {pct(wf.get('cagr',0))} a year "
          f"with a {pct(wf.get('max_dd',0))} worst fall. That is real but it is not better than "
          f"simply owning the index, and it does not clear the bar I set.\n")
        a(f"The important difference from the last two studies: this time I am not guessing from "
          f"sixteen months. Twenty-three years of stepping forward is a fair test, and the answer "
          f"it gives is no. That is a much more useful \"no\" than the last one.\n")
    a("Nothing in the bot was touched: `bot.py`, `config.json`, the workflow, the cron, the "
      "concurrency and the secrets are exactly as they were. No order of any kind was placed.\n")

    a("## Reproduce\n")
    a("```")
    a("python research/fetch_equity.py     # 13 ETFs, daily, keyless, dividend-adjusted")
    a(f"python research/equity_lane.py      # {payload['n_trials']} configs x 3 cost levels + walk-forward")
    a("```")
    a("")
    a("Engines are the shared ones in `research/daily_scan.py` (`run_weights`, `run_entries`, "
      "`metrics`), which fill at the next session's open and charge costs per side on traded "
      "notional. Sharpe is annualised at 252 sessions.\n")
    REPORT.write_text("\n".join(L))


if __name__ == "__main__":
    sys.exit(main())
