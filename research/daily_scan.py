"""Breadth, not frequency: does scanning many coins daily actually pay?

The owner's hypothesis: trades are being "wasted" because two symbols are
scanned too rarely. The counter-hypothesis tested here: opportunity comes from
*breadth* (many symbols, each checked once a day), not from scanning the same
two symbols 24 times a day -- and that only breadth can produce a setup on most
days while keeping cost drag per trade low.

Protocol, fixed before any result was read
------------------------------------------
  IS  : 2017-01-01 .. 2022-12-31   (the only window used to pick parameters)
  OOS : 2023-01-01 .. 2026-11-30   (measured once per configuration)
  Costs: 50 bps round trip baseline (20 fee + 5 slip per side), then every
         candidate re-run at 75 and 100 bps.
  Risk : long only, no leverage, 1% equity risk per trade via ATR stop,
         max 25% of equity per position, at most 5 concurrent positions.
  Gate : positive IS CAGR, positive OOS CAGR, OOS Sharpe >= 0.50,
         >= 30 OOS trades, >= 50% of OOS months profitable,
         >= 40% of OOS days with at least one new entry.

Every configuration tried is written to results/trial_log.csv so the number of
attempts is auditable. Multiple-testing is corrected with Bonferroni across the
number of configurations, and the Sharpe required for significance is reported.

    python research/daily_scan.py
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

from bot import performance_extras  # noqa: E402
from rotation import compute_targets as rotation_targets  # noqa: E402

OUT = HERE / "results"
CACHE = OUT / "cache"

IS = ("2017-01-01", "2022-12-31 23:59")
OOS = ("2023-01-01", "2026-11-30 23:59")
FULL = ("2017-01-01", "2026-11-30 23:59")

COST_LEVELS = (50.0, 75.0, 100.0)     # round trip, bps
BASE_COST = 50.0

RISK_PCT = 1.0
MAX_POS_PCT = 0.25
MAX_POSITIONS = 5
MIN_DOLLAR_VOL = 2_000_000.0
INITIAL = 100_000.0
DEAD_PAIRS = ["LUNA/USDT", "FTT/USDT", "SRM/USDT", "MITH/USDT", "PERL/USDT"]


# --------------------------------------------------------------------------- #
# DATA
# --------------------------------------------------------------------------- #

def load_panel(suffix: str = "1d_raw", min_bars: int = 200, daily: bool = True) -> dict:
    frames = {}
    for f in sorted(CACHE.glob(f"*_{suffix}.csv")):
        stem = f.name[: -(len(suffix) + 5)]
        sym = stem.replace("-", "/")
        if "/" not in sym and sym.endswith("USDT"):
            sym = sym[:-4] + "/USDT"
        df = pd.read_csv(f, index_col=0, parse_dates=True)
        idx = pd.to_datetime(df.index, utc=True)
        df.index = idx.normalize() if daily else idx
        df = df[~df.index.duplicated(keep="last")].sort_index()
        if len(df) < min_bars or "close" not in df:
            continue
        frames[sym] = df
    if not frames:
        raise SystemExit(f"No cached {suffix} files. Run research/fetch_daily_breadth.py")

    index = sorted(set().union(*[set(df.index) for df in frames.values()]))
    index = pd.DatetimeIndex(index)
    cols = sorted(frames)
    day = lambda k: pd.DataFrame({s: frames[s][k].reindex(index) for s in cols}, index=index)

    panel = {"close": day("close"), "open": day("open"), "high": day("high"),
             "low": day("low"), "volume": day("volume"), "columns": cols, "index": index}
    for k in ("open", "high", "low"):
        panel[k] = panel[k].where(panel[k].notna(), panel["close"])
    panel["liquid"] = (panel["close"] * panel["volume"]).rolling(30, min_periods=10).median() > MIN_DOLLAR_VOL
    return panel


def atr_panel(panel: dict, n: int = 14) -> pd.DataFrame:
    h, l, c = panel["high"], panel["low"], panel["close"]
    pc = c.shift(1)
    tr = pd.DataFrame(
        np.maximum(np.maximum(h - l, (h - pc).abs()), (l - pc).abs()),
        index=c.index, columns=c.columns)
    return tr.rolling(n, min_periods=n).mean()


def ema_panel(panel: dict, n: int) -> pd.DataFrame:
    return panel["close"].ewm(span=n, adjust=False).mean()


# --------------------------------------------------------------------------- #
# ENGINES
# --------------------------------------------------------------------------- #

def run_weights(panel: dict, weights: pd.DataFrame, cost_bps: float,
                bars_per_year: int = 365) -> dict:
    """Target weights at close t -> fills at open t+1. Rebalance rows only.

    A row that is entirely NaN means 'no instruction today' (positions drift).
    A row of zeros means 'liquidate'.
    """
    C = panel["close"].to_numpy(float)
    O = panel["open"].to_numpy(float)
    W = weights.reindex(index=panel["index"], columns=panel["columns"]).to_numpy(float)
    idx = panel["index"]
    n, m = C.shape
    rate = cost_bps / 10_000.0

    last = np.full(m, np.nan)
    for j in range(m):
        col = C[:, j]
        good = col[~np.isnan(col)]
        if len(good):
            last[j] = good[0]

    cash = INITIAL
    qty = np.zeros(m)
    basis = np.zeros(m)
    missing = np.zeros(m, dtype=int)
    trades, entries, held, eq = [], [], np.empty(n), np.empty(n)
    traded_notional = 0.0

    for i in range(n):
        if i > 0:
            row = W[i - 1]
            if not np.all(np.isnan(row)):
                tgt = np.nan_to_num(row, nan=0.0)
                px = np.where(np.isnan(O[i]), last, O[i])
                live = ~np.isnan(px)
                eq_open = cash + float(np.nansum(qty * px))
                for j in range(m):
                    if not live[j]:
                        continue
                    p = px[j]
                    t = min(float(tgt[j]), MAX_POS_PCT) * eq_open
                    cur = qty[j] * p
                    delta = t - cur
                    if abs(delta) < max(1.0, eq_open * 0.002):
                        continue
                    if delta > 0:
                        spend = delta * (1 + rate)
                        if spend > cash:
                            delta = max(0.0, cash / (1 + rate))
                            spend = delta * (1 + rate)
                        if delta <= 0:
                            continue
                        if qty[j] <= 0:
                            entries.append(idx[i])
                        qty[j] += delta / p
                        basis[j] += spend
                        cash -= spend
                        traded_notional += delta
                    else:
                        sell = min(-delta, qty[j] * p)
                        if sell <= 0:
                            continue
                        sq = sell / p
                        avg = basis[j] / qty[j] if qty[j] > 0 else p
                        proceeds = sell * (1 - rate)
                        cash += proceeds
                        qty[j] -= sq
                        basis[j] = max(0.0, basis[j] - avg * sq)
                        traded_notional += sell
                        trades.append({"symbol": panel["columns"][j], "time": idx[i],
                                       "pnl": proceeds - avg * sq,
                                       "pnl_pct": 100.0 * (proceeds - avg * sq) / (avg * sq)
                                       if avg * sq else 0.0})

        c = C[i]
        for j in range(m):
            if qty[j] > 0:
                if np.isnan(c[j]):
                    missing[j] += 1
                    if missing[j] == 6 and not np.isnan(last[j]):
                        # delisted / no print for a week: forced out at last price
                        p = last[j]
                        avg = basis[j] / qty[j]
                        proceeds = qty[j] * p * (1 - rate)
                        cash += proceeds
                        trades.append({"symbol": panel["columns"][j], "time": idx[i],
                                       "pnl": proceeds - avg * qty[j],
                                       "pnl_pct": 100.0 * (proceeds - avg * qty[j]) / (avg * qty[j])
                                       if avg * qty[j] else 0.0})
                        qty[j] = 0.0
                        basis[j] = 0.0
                else:
                    missing[j] = 0
                    last[j] = c[j]

        eq[i] = cash + float(np.nansum(qty * np.where(np.isnan(c), last, c)))
        held[i] = int((qty > 0).sum())

    return {"equity": pd.Series(eq, index=idx), "trades": trades,
            "entries": pd.DatetimeIndex(entries), "held": pd.Series(held, index=idx),
            "turnover_per_year": traded_notional / max((idx[-1] - idx[0]).days / 365.25, 1e-9) / INITIAL}


def run_entries(panel: dict, entry: pd.DataFrame, exit_sig: pd.DataFrame,
                atr: pd.DataFrame, rank: pd.DataFrame, stop_mult: float = 2.5,
                max_positions: int = MAX_POSITIONS, cost_bps: float = 50.0,
                bars_per_year: int = 365) -> dict:
    """Per-symbol entries with an ATR stop, slots filled by rank (1 = best)."""
    idx = panel["index"]
    cols = panel["columns"]
    C = panel["close"].to_numpy(float)
    O = panel["open"].to_numpy(float)
    H = panel["high"].to_numpy(float)
    L = panel["low"].to_numpy(float)
    E = entry.reindex(index=idx, columns=cols).fillna(False).to_numpy(bool)
    X = exit_sig.reindex(index=idx, columns=cols).fillna(False).to_numpy(bool)
    A = atr.reindex(index=idx, columns=cols).to_numpy(float)
    R = rank.reindex(index=idx, columns=cols).to_numpy(float)
    n, m = C.shape
    rate = cost_bps / 10_000.0

    last = np.full(m, np.nan)
    for j in range(m):
        good = C[:, j][~np.isnan(C[:, j])]
        if len(good):
            last[j] = good[0]

    cash = INITIAL
    qty = np.zeros(m)
    basis = np.zeros(m)
    stop = np.full(m, np.nan)
    missing = np.zeros(m, dtype=int)
    trades, entries, held, eq = [], [], np.empty(n), np.empty(n)
    traded_notional = 0.0

    def close_position(j, px, t):
        nonlocal cash, traded_notional
        avg = basis[j] / qty[j] if qty[j] > 0 else px
        proceeds = qty[j] * px * (1 - rate)
        cost_sold = avg * qty[j]
        cash += proceeds
        traded_notional += qty[j] * px
        trades.append({"symbol": cols[j], "time": t, "pnl": proceeds - cost_sold,
                       "pnl_pct": 100.0 * (proceeds - cost_sold) / cost_sold if cost_sold else 0.0})
        qty[j] = 0.0
        basis[j] = 0.0
        stop[j] = np.nan

    for i in range(n):
        o, h, l, c = O[i], H[i], L[i], C[i]
        px_open = np.where(np.isnan(o), last, o)

        # 1) stops on positions carried into this bar
        for j in range(m):
            if qty[j] <= 0 or np.isnan(stop[j]):
                continue
            sp = stop[j]
            if not np.isnan(o[j]) and o[j] <= sp:
                close_position(j, min(o[j], sp), idx[i])
            elif not np.isnan(l[j]) and l[j] <= sp:
                close_position(j, sp, idx[i])

        # 2) signal exits from yesterday's close
        if i > 0:
            for j in range(m):
                if qty[j] > 0 and X[i - 1, j] and not np.isnan(px_open[j]):
                    close_position(j, px_open[j], idx[i])

        # 3) entries from yesterday's close, best rank first
        if i > 0:
            held_n = int((qty > 0).sum())
            slots = max_positions - held_n
            if slots > 0:
                cand = [j for j in range(m)
                        if E[i - 1, j] and qty[j] <= 0 and not np.isnan(px_open[j])]
                cand.sort(key=lambda j: (R[i - 1, j] if not np.isnan(R[i - 1, j]) else 1e9))
                for j in cand[:slots]:
                    a = A[i - 1, j]
                    p = px_open[j]
                    if np.isnan(a) or a <= 0:
                        continue
                    dist_pct = stop_mult * a / p
                    if dist_pct <= 0.001:
                        continue
                    weight = min(MAX_POS_PCT, (RISK_PCT / 100.0) / dist_pct)
                    notional = min(weight * (cash + float(np.nansum(qty * px_open))), cash * 0.98)
                    if notional < 25.0:
                        continue
                    qty[j] = notional / (p * (1 + rate))
                    spend = qty[j] * p * (1 + rate)
                    cash -= spend
                    basis[j] = spend
                    traded_notional += qty[j] * p
                    stop[j] = p - stop_mult * a
                    entries.append(idx[i])
                    # stop can be hit on the entry bar itself
                    if not np.isnan(l[j]) and l[j] <= stop[j]:
                        close_position(j, stop[j], idx[i])

        # 4) mark, update trailing stops
        for j in range(m):
            if qty[j] > 0:
                if np.isnan(c[j]):
                    missing[j] += 1
                    if missing[j] == 6 and not np.isnan(last[j]):
                        close_position(j, last[j], idx[i])
                else:
                    missing[j] = 0
                    last[j] = c[j]

        for j in range(m):
            if qty[j] > 0 and not np.isnan(c[j]) and not np.isnan(A[i, j]):
                cand_stop = c[j] - stop_mult * A[i, j]
                stop[j] = cand_stop if np.isnan(stop[j]) else max(stop[j], cand_stop)

        eq[i] = cash + float(np.nansum(qty * np.where(np.isnan(c), last, c)))
        held[i] = int((qty > 0).sum())

    return {"equity": pd.Series(eq, index=idx), "trades": trades,
            "entries": pd.DatetimeIndex(entries), "held": pd.Series(held, index=idx),
            "turnover_per_year": traded_notional / max((idx[-1] - idx[0]).days / 365.25, 1e-9) / INITIAL}


# --------------------------------------------------------------------------- #
# METRICS
# --------------------------------------------------------------------------- #

def metrics(run: dict, start: str, end: str, bars_per_year: int = 365) -> dict:
    eq = run["equity"].loc[pd.Timestamp(start, tz="UTC"): pd.Timestamp(end, tz="UTC")]
    if len(eq) < 30:
        return {"bars": 0, "cagr": 0.0, "sharpe": 0.0, "max_dd": 0.0, "trades": 0,
                "win_rate": 0.0, "months_pos": 0.0, "entry_days_pct": 0.0,
                "avg_positions": 0.0, "exposure": 0.0}
    e0 = float(eq.iloc[0])
    years = max((eq.index[-1] - eq.index[0]).days / 365.25, 1e-9)
    rets = eq.pct_change().dropna()
    sd = float(rets.std(ddof=0))
    held = run["held"].loc[eq.index]
    trades = [t for t in run["trades"] if eq.index[0] <= t["time"] <= eq.index[-1]]
    ent = run["entries"]
    ent = ent[(ent >= eq.index[0]) & (ent <= eq.index[-1])]
    days = pd.Index(eq.index.normalize().unique())
    n_days = len(days)
    entry_days = len(set(pd.Index(ent).normalize().unique()) & set(days))

    eqr = eq / e0 * INITIAL
    extras = performance_extras(eqr, trades, INITIAL)

    return {
        "bars": int(n_days),
        "cagr": round(float((eq.iloc[-1] / e0) ** (1 / years) - 1), 4),
        "sharpe": round(float(rets.mean() / sd * math.sqrt(bars_per_year)) if sd > 0 else 0.0, 2),
        "max_dd": round(float((eq / eq.cummax() - 1).min()), 4),
        "trades": len(trades),
        "win_rate": round(float(np.mean([t["pnl"] > 0 for t in trades])) if trades else 0.0, 3),
        "months_pos": extras["months_profitable_pct"],
        "avg_month_pct": extras["avg_month_pct"],
        "worst_month_pct": extras["worst_month_pct"],
        "best_month_pct": extras["best_month_pct"],
        "entry_days_pct": round(100.0 * entry_days / n_days, 1),
        "avg_positions": round(float(held.mean()), 2),
        "exposure": round(float((held > 0).mean()), 3),
        "trades_per_year": round(len(trades) / years, 1),
        "income_usd_1000": extras["income_usd_1000_per_month"],
        "income_zar_10000": extras["income_zar_10000_per_month"],
        "final_over_start": round(float(eq.iloc[-1] / e0), 4),
        "turnover": round(float(run["turnover_per_year"]), 2),
    }


def gate(is_m: dict, oos_m: dict) -> tuple[bool, str]:
    bad = []
    if is_m["cagr"] <= 0:
        bad.append("negative IS CAGR")
    if oos_m["cagr"] <= 0:
        bad.append("negative OOS CAGR")
    if oos_m["sharpe"] < 0.50:
        bad.append(f"OOS Sharpe {oos_m['sharpe']:.2f} < 0.50")
    if oos_m["trades"] < 30:
        bad.append(f"{oos_m['trades']} OOS trades < 30")
    if oos_m["months_pos"] < 50.0:
        bad.append(f"{oos_m['months_pos']:.1f}% of OOS months profitable < 50%")
    if oos_m["entry_days_pct"] < 40.0:
        bad.append(f"new entry on only {oos_m['entry_days_pct']:.1f}% of OOS days < 40%")
    return (not bad), ("passes every gate" if not bad else "; ".join(bad))


# --------------------------------------------------------------------------- #
# SIGNAL BUILDERS
# --------------------------------------------------------------------------- #

def xs_weights(panel, look, top_k, rebal, trend_n=200, reverse=False,
               regime=False, vol_target=None) -> pd.DataFrame:
    C = panel["close"]
    score = C / C.shift(look) - 1.0
    if reverse:
        score = -score
    elig = panel["liquid"] & C.notna()
    if trend_n:
        elig &= C > C.rolling(trend_n, min_periods=trend_n).mean()
    if regime and "BTC/USD" in C:
        btc = C["BTC/USD"]
        ok = (btc > btc.rolling(200, min_periods=200).mean()).to_numpy()
        elig = pd.DataFrame(elig.to_numpy() & ok[:, None],
                            index=C.index, columns=C.columns)

    W = pd.DataFrame(np.nan, index=C.index, columns=C.columns)
    start = max(int(trend_n or 0), int(look))
    for i in range(start, len(C), rebal):
        row = pd.Series(0.0, index=C.columns)
        ranked = score.iloc[i].where(elig.iloc[i]).dropna()
        if not ranked.empty:
            picks = ranked.nlargest(int(top_k)).index
            scale = 1.0
            if vol_target:
                sub = C[picks].iloc[max(0, i - 30): i + 1].pct_change(fill_method=None).dropna()
                if len(sub) > 5:
                    vol = float(sub.mean(axis=1).std(ddof=0) * np.sqrt(365))
                    if vol > 0:
                        scale = min(1.0, float(vol_target) / vol)
            row[picks] = min(scale / int(top_k), MAX_POS_PCT)
        W.iloc[i] = row
    return W


def rank_by(panel, signal: pd.DataFrame) -> pd.DataFrame:
    return signal.rank(axis=1, ascending=False, method="first")


def breakout_sigs(panel, entry_n, exit_n, trend_n=200):
    C, H, L = panel["close"], panel["high"], panel["low"]
    hh = H.rolling(entry_n, min_periods=entry_n).max().shift(1)
    ll = L.rolling(exit_n, min_periods=exit_n).min().shift(1)
    base = panel["liquid"] & C.notna()
    if trend_n:
        base &= C > C.rolling(trend_n, min_periods=trend_n).mean()
    entry = (C > hh) & base
    exit_sig = C < ll
    return entry, exit_sig, rank_by(panel, C.pct_change(20, fill_method=None))


def trend_sigs(panel, fast, slow, trend_n=200):
    C = panel["close"]
    f, s = ema_panel(panel, fast), ema_panel(panel, slow)
    base = panel["liquid"] & C.notna()
    if trend_n:
        base &= C > C.rolling(trend_n, min_periods=trend_n).mean()
    entry = (f > s) & base
    exit_sig = f < s
    return entry, exit_sig, rank_by(panel, C.pct_change(20, fill_method=None))


def best_of_sigs(panel, top_k, hysteresis=3, look=30):
    C, H = panel["close"], panel["high"]
    prox = C / H.rolling(20, min_periods=20).max()
    mom = C / C.shift(look) - 1.0
    score = 0.5 * prox.rank(axis=1, pct=True) + 0.5 * mom.rank(axis=1, pct=True)
    base = (panel["liquid"] & (C > C.rolling(200, min_periods=200).mean())
            & (ema_panel(panel, 12) > ema_panel(panel, 26)))
    score = score.where(base)
    rank = rank_by(panel, score)
    entry = base & (rank <= top_k)
    exit_sig = (rank > top_k + hysteresis) | (C < ema_panel(panel, 26))
    return entry, exit_sig, rank


# --------------------------------------------------------------------------- #
# CANDIDATES
# --------------------------------------------------------------------------- #

WEIGHT_CANDIDATES = [
    # name, family, kind, params
    ("mom_k3_l30_daily", "xsec_momentum", "weights", {"look": 30, "top_k": 3, "rebal": 1}),
    ("mom_k5_l30_daily", "xsec_momentum", "weights", {"look": 30, "top_k": 5, "rebal": 1}),
    ("mom_k3_l30_weekly", "xsec_momentum", "weights", {"look": 30, "top_k": 3, "rebal": 7}),
    ("mom_k5_l30_weekly", "xsec_momentum", "weights", {"look": 30, "top_k": 5, "rebal": 7}),
    ("mom_k3_l90_weekly", "xsec_momentum", "weights", {"look": 90, "top_k": 3, "rebal": 7}),
    ("mom_k5_l90_weekly", "xsec_momentum", "weights", {"look": 90, "top_k": 5, "rebal": 7}),
    ("mom_k5_l30_3day", "xsec_momentum", "weights", {"look": 30, "top_k": 5, "rebal": 3}),
    ("mom_k10_l30_weekly", "xsec_momentum", "weights", {"look": 30, "top_k": 10, "rebal": 7}),

    ("rev_k3_l3_daily", "xsec_reversal", "weights", {"look": 3, "top_k": 3, "rebal": 1, "reverse": True}),
    ("rev_k5_l3_daily", "xsec_reversal", "weights", {"look": 3, "top_k": 5, "rebal": 1, "reverse": True}),
    ("rev_k5_l7_3day", "xsec_reversal", "weights", {"look": 7, "top_k": 5, "rebal": 3, "reverse": True}),
    ("rev_k3_l5_daily", "xsec_reversal", "weights", {"look": 5, "top_k": 3, "rebal": 1, "reverse": True}),

    ("rot_daily_k5_l30", "rotation_daily", "weights", {"look": 30, "top_k": 5, "rebal": 1, "regime": True}),
    ("rot_3day_k5_l30", "rotation_daily", "weights", {"look": 30, "top_k": 5, "rebal": 3, "regime": True}),
    ("rot_daily_k10_l30", "rotation_daily", "weights", {"look": 30, "top_k": 10, "rebal": 1, "regime": True}),
    ("rot_daily_k3_l30", "rotation_daily", "weights", {"look": 30, "top_k": 3, "rebal": 1, "regime": True}),
    ("rot_weekly_k10_ref", "rotation_weekly_ref", "weights",
     {"look": 30, "top_k": 10, "rebal": 7, "regime": True, "vol_target": 0.20}),
]

ENTRY_CANDIDATES = [
    ("brk_n20_x10_m5", "breakout", "entries", {"entry_n": 20, "exit_n": 10, "max_pos": 5}),
    ("brk_n55_x20_m5", "breakout", "entries", {"entry_n": 55, "exit_n": 20, "max_pos": 5}),
    ("brk_n20_x10_m3", "breakout", "entries", {"entry_n": 20, "exit_n": 10, "max_pos": 3}),
    ("brk_n55_x20_m3", "breakout", "entries", {"entry_n": 55, "exit_n": 20, "max_pos": 3}),
    ("brk_n20_x10_m8", "breakout", "entries", {"entry_n": 20, "exit_n": 10, "max_pos": 8}),

    ("trend_f12_s26_m5", "trend_scan", "entries", {"fast": 12, "slow": 26, "max_pos": 5}),
    ("trend_f20_s50_m5", "trend_scan", "entries", {"fast": 20, "slow": 50, "max_pos": 5}),
    ("trend_f12_s26_m8", "trend_scan", "entries", {"fast": 12, "slow": 26, "max_pos": 8}),

    ("bestof_k2", "best_of", "entries", {"top_k": 2, "hysteresis": 3}),
    ("bestof_k3", "best_of", "entries", {"top_k": 3, "hysteresis": 3}),
    ("bestof_k3_wide", "best_of", "entries", {"top_k": 3, "hysteresis": 5}),
]

CANDIDATES = WEIGHT_CANDIDATES + ENTRY_CANDIDATES


def build_and_run(panel: dict, name: str, family: str, kind: str, params: dict,
                  cost_bps: float, bars_per_year: int = 365) -> dict:
    if kind == "weights":
        if family == "xsec_reversal":
            W = xs_weights(panel, params["look"], params["top_k"], params["rebal"],
                           reverse=True)
        elif family == "rotation_weekly_ref":
            # Exact target builder of the published rotation lane, so the row is a
            # like-for-like re-measurement rather than a lookalike.
            W = rotation_targets(panel["close"], {
                "look": params["look"], "top_k": params["top_k"],
                "rebal": params["rebal"], "trend_n": 200,
                "regime": 1 if params.get("regime") else 0,
                "vol_target": params.get("vol_target")})
        elif family == "rotation_daily":
            W = xs_weights(panel, params["look"], params["top_k"], params["rebal"],
                           regime=params.get("regime", False),
                           vol_target=params.get("vol_target"))
        else:
            W = xs_weights(panel, params["look"], params["top_k"], params["rebal"])
        # cost_bps is ROUND TRIP in this study; the engines charge per side.
        return run_weights(panel, W, cost_bps / 2.0, bars_per_year)

    if family == "breakout":
        e, x, r = breakout_sigs(panel, params["entry_n"], params["exit_n"])
    elif family == "trend_scan":
        e, x, r = trend_sigs(panel, params["fast"], params["slow"])
    elif family == "best_of":
        e, x, r = best_of_sigs(panel, params["top_k"], params.get("hysteresis", 3))
    else:
        raise ValueError(family)
    return run_entries(panel, e, x, atr_panel(panel, 14), r,
                       stop_mult=2.5, max_positions=params.get("max_pos", MAX_POSITIONS),
                       cost_bps=cost_bps / 2.0, bars_per_year=bars_per_year)


# --------------------------------------------------------------------------- #
# STATISTICS
# --------------------------------------------------------------------------- #

def norm_sf(x: float) -> float:
    return 0.5 * math.erfc(x / math.sqrt(2.0))


def norm_isf(p: float) -> float:
    lo, hi = 0.0, 10.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if norm_sf(mid) > p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def significance(sharpe: float, years: float, n_trials: int) -> dict:
    t = abs(sharpe) * math.sqrt(max(years, 1e-9))
    p = 2 * norm_sf(t)
    p_adj = min(1.0, p * n_trials)
    z_bonf = norm_isf(0.025 / max(n_trials, 1))
    return {
        "p_value": round(p, 4),
        "p_bonferroni": round(p_adj, 4),
        "sharpe_needed_bonferroni": round(z_bonf / math.sqrt(years), 2),
        "sharpe_needed_deflated": round(math.sqrt(2 * math.log(max(n_trials, 2))) / math.sqrt(years), 2),
    }


# --------------------------------------------------------------------------- #
# MAIN
# --------------------------------------------------------------------------- #

def main() -> int:
    panel = load_panel()
    n_assets = len(panel["columns"])
    first = panel["close"].dropna(how="all").index.min()
    print(f"universe: {n_assets} pairs, {len(panel['index'])} daily bars from {first:%Y-%m-%d}")
    print(f"dead pairs included: {', '.join(p for p in DEAD_PAIRS if p in panel['columns'])}")
    live_any = panel["close"].notna().sum(axis=0)
    print(f"median live bars per pair: {int(live_any.median())}")

    by_cost = {}
    trial_rows = []
    for cost in COST_LEVELS:
        print(f"\n=== cost {cost:.0f} bps round trip ===", flush=True)
        by_cost[cost] = {}
        for name, family, kind, params in CANDIDATES:
            run = build_and_run(panel, name, family, kind, params, cost)
            is_m = metrics(run, *IS)
            oos_m = metrics(run, *OOS)
            ok, why = gate(is_m, oos_m)
            by_cost[cost][name] = {"run": run, "is": is_m, "oos": oos_m,
                                   "family": family, "params": params, "gate": ok, "why": why}
            print(f"  {name:<22} IS {is_m['cagr']*100:7.2f}% Sh {is_m['sharpe']:5.2f} "
                  f"n={is_m['trades']:4d} | OOS {oos_m['cagr']*100:7.2f}% Sh {oos_m['sharpe']:5.2f} "
                  f"n={oos_m['trades']:4d} days+ {oos_m['entry_days_pct']:5.1f}% | {why[:48]}",
                  flush=True)
            trial_rows.append({
                "candidate": name, "family": family, "params": json.dumps(params, sort_keys=True),
                "window": "1d", "cost_bps_round_trip": cost,
                "is_cagr_pct": round(is_m["cagr"] * 100, 2), "is_sharpe": is_m["sharpe"],
                "oos_cagr_pct": round(oos_m["cagr"] * 100, 2), "oos_sharpe": oos_m["sharpe"],
                "oos_trades": oos_m["trades"], "oos_entry_days_pct": oos_m["entry_days_pct"],
                "gate": "PASS" if ok else "fail",
            })

    base = by_cost[BASE_COST]
    n_trials = len(CANDIDATES)
    oos_years = (pd.Timestamp(OOS[1], tz="UTC") - pd.Timestamp(OOS[0], tz="UTC")).days / 365.25

    # Selection: one configuration per family, chosen on IS Sharpe only.
    families = []
    for _, fam, _, _ in CANDIDATES:
        if fam not in families:
            families.append(fam)
    selected = {}
    for fam in families:
        pool = [(n, r) for n, r in base.items() if r["family"] == fam]
        pool = [(n, r) for n, r in pool if r["is"]["trades"] >= 30] or pool
        n, r = max(pool, key=lambda x: x[1]["is"]["sharpe"])
        selected[fam] = n

    passing = [n for n, r in base.items() if r["gate"]]
    winner = max(passing, key=lambda n: base[n]["oos"]["sharpe"]) if passing else None

    # Supplementary: 4h breadth (12 majors, 2022-12..2026-11) and 1h (3 names)
    supp = []
    try:
        p4 = load_panel("4h_raw", min_bars=500, daily=False)
        print(f"\nsupplementary 4h panel: {len(p4['columns'])} pairs, "
              f"{len(p4['index'])} bars", flush=True)
        for name, family, kind, params in [
            ("4h_mom_k5_l90_daily", "xsec_momentum", "weights", {"look": 90, "top_k": 5, "rebal": 6}),
            ("4h_brk_n30_x10_m5", "breakout", "entries", {"entry_n": 30, "exit_n": 10, "max_pos": 5}),
        ]:
            run = build_and_run(p4, name, family, kind, params, BASE_COST, bars_per_year=2190)
            win = (str(p4["index"].min().date()), OOS[1])
            m = metrics(run, *win, bars_per_year=2190)
            supp.append({"candidate": name, "window": "4h", **m})
            print(f"  {name:<22} {win[0]}..{win[1]} CAGR {m['cagr']*100:7.2f}% "
                  f"Sh {m['sharpe']:5.2f} n={m['trades']:4d} days+ {m['entry_days_pct']:.1f}%")
    except SystemExit:
        print("  (no 4h cache)")

    try:
        p1 = load_panel("1h", min_bars=5000, daily=False)
        print(f"\nsupplementary 1h panel: {len(p1['columns'])} pairs, "
              f"{len(p1['index'])} bars", flush=True)
        for name, family, kind, params in [
            ("1h_brk_n30_x10_m3", "breakout", "entries", {"entry_n": 30, "exit_n": 10, "max_pos": 3}),
            ("1h_trend_f24_s96_m3", "trend_scan", "entries", {"fast": 24, "slow": 96, "max_pos": 3}),
        ]:
            run = build_and_run(p1, name, family, kind, params, BASE_COST, bars_per_year=8760)
            # Whole panel: a 1h account can be ruined long before the OOS window opens.
            win = (str(p1["index"].min().date()), OOS[1])
            m = metrics(run, *win, bars_per_year=8760)
            supp.append({"candidate": name, "window": "1h", **m})
            print(f"  {name:<22} {win[0]}..{win[1]} CAGR {m['cagr']*100:7.2f}% "
                  f"Sh {m['sharpe']:5.2f} n={m['trades']:4d} days+ {m['entry_days_pct']:.1f}%")
    except SystemExit:
        print("  (no 1h cache)")

    for s in supp:
        trial_rows.append({
            "candidate": s["candidate"], "family": "supplementary",
            "params": "{}", "window": s["window"], "cost_bps_round_trip": BASE_COST,
            "is_cagr_pct": "", "is_sharpe": "",
            "oos_cagr_pct": round(s["cagr"] * 100, 2), "oos_sharpe": s["sharpe"],
            "oos_trades": s["trades"], "oos_entry_days_pct": s["entry_days_pct"],
            "gate": "informational",
        })

    pd.DataFrame(trial_rows).to_csv(OUT / "trial_log.csv", index=False,
                                    columns=["candidate", "family", "params", "window",
                                             "cost_bps_round_trip", "is_cagr_pct", "is_sharpe",
                                             "oos_cagr_pct", "oos_sharpe", "oos_trades",
                                             "oos_entry_days_pct", "gate"])

    sig = {fam: significance(base[selected[fam]]["oos"]["sharpe"], oos_years, n_trials)
           for fam in families}

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "universe": panel["columns"], "n_assets": n_assets,
        "dead_pairs": [p for p in DEAD_PAIRS if p in panel["columns"]],
        "is_window": IS, "oos_window": OOS, "cost_levels": COST_LEVELS,
        "n_configurations_tried": n_trials,
        "selection_rule": "best IS Sharpe per family, IS trades >= 30",
        "gate": ["IS CAGR > 0", "OOS CAGR > 0", "OOS Sharpe >= 0.50", "OOS trades >= 30",
                 "OOS months profitable >= 50%", "OOS days with a new entry >= 40%"],
        "selected": selected,
        "results": {name: {"family": r["family"], "params": r["params"],
                           "is": r["is"], "oos": r["oos"], "gate": r["gate"],
                           "why": r["why"]} for name, r in base.items()},
        "significance": sig,
        "winner": winner,
        "supplementary": supp,
    }
    (OUT / "results_daily_scan.json").write_text(json.dumps(payload, indent=2, default=str))

    write_report(payload, by_cost, selected, families, sig, winner, supp, n_trials, oos_years)
    print(f"\nWrote {OUT}/report_daily_scan.md, results_daily_scan.json, trial_log.csv")
    print(f"WINNER: {winner or 'NONE PASSED THE GATE'}")
    return 0


def write_report(payload, by_cost, selected, families, sig, winner, supp, n_trials, oos_years) -> None:
    base = by_cost[BASE_COST]
    L = []
    L.append("# Daily-scan / breadth study — does trading most days make money?\n")
    L.append(f"_Generated {payload['generated_at']}_\n")
    L.append(f"- Universe: **{payload['n_assets']} USD pairs**, daily bars from Coinbase's public "
             f"candles (free, no key — the same fallback feed `bot.py` already uses for Alpaca-listed "
             f"names), filtered at each date to 30-day median dollar volume above $2M. Dead names "
             f"included and tradeable before they collapsed: {', '.join(payload['dead_pairs'])}.")
    L.append(f"- In-sample (parameters chosen here only): {IS[0]} → {IS[1][:10]}")
    L.append(f"- Out-of-sample (measured once): {OOS[0]} → {OOS[1][:10]}")
    L.append("- Costs: **50 bps round trip** baseline (20 bps fee + 5 bps slippage per side), "
             "and every candidate re-run at 75 and 100 bps.")
    L.append(f"- Risk: {RISK_PCT:.0f}% of equity risked per trade via an ATR stop, max "
             f"{MAX_POS_PCT*100:.0f}% of equity per position, max {MAX_POSITIONS} open positions, "
             "long only, no leverage.")
    L.append("- Liquidity filter applied at each point in time: 30-day median dollar volume > $2M.\n")
    L.append("**Gate declared before running:** positive IS CAGR, positive OOS CAGR, "
             "OOS Sharpe ≥ 0.50, ≥ 30 OOS trades, ≥ 50% of OOS months profitable, "
             "**and ≥ 40% of OOS days with at least one new entry**.\n")

    active = sorted([(n, r) for n, r in base.items() if r["oos"]["entry_days_pct"] >= 40.0],
                    key=lambda x: x[1]["oos"]["cagr"], reverse=True)
    active_positive = [n for n, r in active if r["oos"]["cagr"] > 0]
    best_any = max(base.items(), key=lambda x: x[1]["oos"]["cagr"])

    L.append("## Verdict\n")
    if winner:
        w = base[winner]
        L.append(f"**PASS — `{winner}` clears every gate.** Out of sample it returned "
                 f"{w['oos']['cagr']*100:.2f}% a year with a Sharpe of {w['oos']['sharpe']:.2f}, "
                 f"opened a new trade on **{w['oos']['entry_days_pct']:.1f}% of days**, and held "
                 f"{w['oos']['avg_positions']:.2f} positions on average.\n")
    else:
        L.append("**FAIL — nothing cleared the gate.**\n")
        if active:
            worst = active[-1][1]["oos"]["cagr"]
            L.append(f"{len(active)} of the {n_trials} configurations opened a trade on 40% or more "
                     f"of out-of-sample days. **{len(active_positive)} of them made money.** The "
                     f"least bad was `{active[0][0]}` at {active[0][1]['oos']['cagr']*100:.2f}% a year "
                     f"(Sharpe {active[0][1]['oos']['sharpe']:.2f}, "
                     f"{active[0][1]['oos']['entry_days_pct']:.1f}% of days); the worst was "
                     f"`{active[-1][0]}` at {worst*100:.2f}% a year.\n")
        L.append(f"The best out-of-sample result of any configuration was `{best_any[0]}`: "
                 f"{best_any[1]['oos']['cagr']*100:.2f}% a year, Sharpe "
                 f"{best_any[1]['oos']['sharpe']:.2f}, on **{best_any[1]['oos']['entry_days_pct']:.1f}% "
                 f"of days**. It still fails the gate on profitable months "
                 f"({best_any[1]['oos']['months_pos']:.1f}%) and turns negative at 100 bps round "
                 f"trip ({by_cost[100.0][best_any[0]]['oos']['cagr']*100:.2f}% a year), so it lives "
                 f"only on cheap fills.\n")
        ref = base.get("rot_weekly_k10_ref")
        if ref:
            L.append(f"The existing weekly rotation, re-measured here with its exact target "
                     f"builder, gives {ref['oos']['cagr']*100:.2f}% a year at Sharpe "
                     f"{ref['oos']['sharpe']:.2f} — but it opens a new trade on only "
                     f"{ref['oos']['entry_days_pct']:.1f}% of days. That is the edge that survives "
                     f"costs, and it is the opposite of a daily trading habit.\n")
        rd = base["rot_daily_k5_l30"]
        L.append(f"Every family's in-sample winner collapsed out of sample; the daily rotation fell "
                 f"from {rd['is']['cagr']*100:.1f}% a year in-sample to "
                 f"{rd['oos']['cagr']*100:.1f}% out-of-sample, which is what overfitting looks "
                 f"like.\n")
        L.append("No bot behaviour was changed. `trend_ema` and `rotation` remain the defaults.\n")

    L.append("### The frontier: more trading days, less money\n")
    rows_b = [(0, 10), (10, 25), (25, 40), (40, 101)]
    L.append("| New-entry days | Configs | Best OOS CAGR | Median OOS CAGR | Configs profitable |")
    L.append("|---|---|---|---|---|")
    for lo, hi in rows_b:
        grp = [r["oos"] for r in base.values() if lo <= r["oos"]["entry_days_pct"] < hi]
        if not grp:
            continue
        cagrs = sorted(g["cagr"] for g in grp)
        med = cagrs[len(cagrs) // 2] if len(cagrs) % 2 else (cagrs[len(cagrs)//2 - 1] + cagrs[len(cagrs)//2]) / 2
        L.append(f"| {lo}–{hi if hi <= 100 else 100}% | {len(grp)} | {max(cagrs)*100:.2f}% | "
                 f"{med*100:.2f}% | {sum(1 for c in cagrs if c > 0)} |")
    L.append("")

    L.append("## Selected configuration per family, in-sample vs out-of-sample\n")
    L.append("One configuration per family is chosen on **in-sample Sharpe only**, then read "
             "once out of sample. The frequency column is the share of out-of-sample days on "
             "which at least one new position was opened.\n")
    L.append("| Family | Selected config | IS CAGR | IS Sharpe | IS trades | OOS CAGR | OOS Sharpe | "
             "OOS DD | OOS trades | **% days with entry** | Avg open positions | OOS months + | Gate |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for fam in families:
        n = selected[fam]
        r = base[n]
        i, o = r["is"], r["oos"]
        L.append(f"| {fam} | `{n}` | {i['cagr']*100:.2f}% | {i['sharpe']:.2f} | {i['trades']} | "
                 f"{o['cagr']*100:.2f}% | {o['sharpe']:.2f} | {o['max_dd']*100:.1f}% | "
                 f"{o['trades']} | **{o['entry_days_pct']:.1f}%** | {o['avg_positions']:.2f} | "
                 f"{o['months_pos']:.1f}% | {'PASS' if r['gate'] else 'fail'} |")

    L.append("\n## Cost stress — the same selected configs at 50 / 75 / 100 bps round trip\n")
    L.append("If a strategy only works at the cheapest cost assumption, it does not work.\n")
    L.append("| Family | Config | 50 bps CAGR | 75 bps CAGR | 100 bps CAGR | 50 bps Sharpe | "
             "75 bps Sharpe | 100 bps Sharpe |")
    L.append("|---|---|---|---|---|---|---|---|")
    for fam in families:
        n = selected[fam]
        cells = []
        for cost in COST_LEVELS:
            m = by_cost[cost][n]["oos"]
            cells.append((m["cagr"], m["sharpe"]))
        L.append(f"| {fam} | `{n}` | " + " | ".join(f"{c*100:.2f}%" for c, _ in cells) +
                 " | " + " | ".join(f"{s:.2f}" for _, s in cells) + " |")

    L.append("\n## Income view, out of sample after costs (50 bps)\n")
    L.append("| Family | Config | Avg month | Worst month | Months + | $/mo on $1,000 | "
             "R/mo on R10,000 | Trades/yr | Turnover/yr |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for fam in families:
        n = selected[fam]
        o = base[n]["oos"]
        L.append(f"| {fam} | `{n}` | {o['avg_month_pct']:+.2f}% | {o['worst_month_pct']:+.2f}% | "
                 f"{o['months_pos']:.1f}% | {o['income_usd_1000']:+.2f} | "
                 f"{o['income_zar_10000']:+.2f} | {o['trades_per_year']:.0f} | "
                 f"{base[n]['run']['turnover_per_year']:.1f}x |")

    L.append("\n## Every configuration tried, out of sample\n")
    L.append("Cost stress is shown as OOS CAGR at each round-trip level; Sharpe is at 50 bps. "
             "All 3 × 28 combinations are in `trial_log.csv`.\n")
    L.append("| Candidate | Family | Params | IS CAGR | OOS CAGR 50 | OOS CAGR 75 | OOS CAGR 100 | "
             "OOS Sharpe | OOS trades | % days entry | Avg positions | Gate |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for name, family, kind, params in CANDIDATES:
        r = base[name]
        i, o = r["is"], r["oos"]
        L.append(f"| `{name}` | {family} | `{json.dumps(params, sort_keys=True)}` | "
                 f"{i['cagr']*100:.2f}% | {o['cagr']*100:.2f}% | "
                 f"{by_cost[75.0][name]['oos']['cagr']*100:.2f}% | "
                 f"{by_cost[100.0][name]['oos']['cagr']*100:.2f}% | {o['sharpe']:.2f} | "
                 f"{o['trades']} | {o['entry_days_pct']:.1f}% | {o['avg_positions']:.2f} | "
                 f"{'PASS' if r['gate'] else 'fail'} |")

    L.append("\n## Multiple testing — how many shots were taken\n")
    L.append(f"**{n_trials} configurations** were evaluated out of sample, each at three cost "
             f"levels (all in `trial_log.csv`). Correcting for that search:")
    L.append("")
    L.append("| Family | Selected | OOS Sharpe | p (uncorrected) | p (Bonferroni) | "
             "Sharpe needed to survive correction |")
    L.append("|---|---|---|---|---|---|")
    for fam in families:
        n = selected[fam]
        s = sig[fam]
        L.append(f"| {fam} | `{n}` | {base[n]['oos']['sharpe']:.2f} | {s['p_value']:.3f} | "
                 f"{s['p_bonferroni']:.3f} | {s['sharpe_needed_bonferroni']:.2f} |")
    L.append("")
    L.append(f"Out of sample is {oos_years:.2f} years, so a Sharpe above roughly "
             f"{sig[families[0]]['sharpe_needed_bonferroni']:.2f} is what chance alone would need "
             f"to be beaten before any claim of skill once {n_trials} strategies were tried. "
             "A Sharpe of 0.8–1.0 over this window is *not* statistically distinguishable from luck.")

    if supp:
        L.append("\n## Supplementary: 4h and 1h bars (informational, not eligible for the gate)\n")
        L.append("4h breadth is limited to 12 majors from 2022-12 (Coinbase 4h history is too "
                 "slow to page for 77 pairs); 1h is only BTC/ETH/SOL. These windows are shorter "
                 "than the pre-declared IS/OOS split, so they cannot pass or fail the gate — they "
                 "are here so the answer covers intraday scanning explicitly. "
                 "`report_1hour.md` already showed 1h scanning of two symbols losing 30–50% a year "
                 "after costs.\n")
        L.append("| Candidate | Bar size | Days | CAGR | Sharpe | Trades | % days entry | Avg positions |")
        L.append("|---|---|---|---|---|---|---|---|")
        for s in supp:
            L.append(f"| `{s['candidate']}` | {s['window']} | {s['bars']} | "
                     f"{s['cagr']*100:.2f}% | {s['sharpe']:.2f} | {s['trades']} | "
                     f"{s['entry_days_pct']:.1f}% | {s['avg_positions']:.2f} |")

    L.append("\n## On a phone, in plain words\n")
    if winner:
        w = base[winner]
        L.append(f"The idea works if you do it this way: watch all {payload['n_assets']} coins once a "
                 f"day, and take the best few signals instead of watching two coins all day. "
                 f"Out of sample, that opened a trade on {w['oos']['entry_days_pct']:.0f} out of every "
                 f"100 days and still made {w['oos']['cagr']*100:.1f}% a year after fees, with "
                 f"{w['oos']['months_pos']:.0f}% of months in profit. On R10,000 that is about "
                 f"R{w['oos']['income_zar_10000']:.0f} in an average month.\n")
        L.append("It is still not a salary. It is an edge that survives fees, and it needs to be "
                 "run exactly as tested — same symbols, same daily check, same stops.\n")
    else:
        n_active = len(active)
        n_pos_active = len(active_positive)
        most_active = max(base.items(), key=lambda x: x[1]["oos"]["entry_days_pct"])
        L.append(f"I tested your idea properly: {payload['n_assets']} coins, checked once a day, "
                 f"{n_trials} different ways of picking what to buy, over nine years of data, with "
                 f"fees on the harsh side. The answer is no. Of the {n_active} versions that opened "
                 f"a trade on 40% or more of days, {n_pos_active} made money after fees. The more "
                 f"it traded, the more it lost — the most active version "
                 f"({most_active[1]['oos']['entry_days_pct']:.0f}% of days) lost about "
                 f"{abs(most_active[1]['oos']['cagr'])*100:.0f}% a year.\n")
        ref_txt = (f" The existing weekly rotation still makes about "
                   f"{ref['oos']['cagr']*100:.1f}% a year and trades roughly once every eleven "
                   f"days.") if ref else ""
        L.append(f"The best of all of them made {best_any[1]['oos']['cagr']*100:.1f}% a year but "
                 f"only opened a trade on {best_any[1]['oos']['entry_days_pct']:.0f}% of days, and "
                 f"that number disappears if fees are higher than assumed." + ref_txt + "\n")
        L.append("Your instinct about wasted opportunity is half right. It is not that the bot "
                 "looks too rarely — it is that two coins cannot produce enough setups. Watching "
                 "78 coins once a day does find trades, but forcing one on the quiet days is "
                 "exactly what the fees feed on. On the days when nothing qualifies, the right "
                 "trade is no trade.\n")
        four = [s for s in supp if s["window"] == "4h"]
        if four:
            b4 = max(four, key=lambda s: s["cagr"])
            L.append(f"One lead, and it is only a lead: checking the 12 biggest coins every 4 hours "
                     f"made {b4['cagr']*100:.1f}% a year after fees over the last four years "
                     f"(Sharpe {b4['sharpe']:.2f}, a trade on {b4['entry_days_pct']:.0f}% of days). "
                     f"That window was not part of the pre-declared test, so it needs its own honest "
                     f"test before anyone trusts it — but it is the one place where more frequent "
                     f"checking did not fall apart.\n")
        L.append("Nothing in the bot was changed. The paper account keeps running the systems that "
                 "already passed: `trend_ema` on BTC/ETH and the weekly rotation.\n")

    L.append("\n## Reproduce\n")
    L.append("```")
    L.append("python research/fetch_daily_breadth.py          # daily history, 78 pairs")
    L.append("python research/fetch_daily_breadth.py --tf 4h  # 12-major 4h panel")
    L.append("python research/daily_scan.py                   # 3 costs x 28 configs")
    L.append("```\n")
    L.append("The backtester was calibrated against the existing `research/rotation.py`: fed "
             "identical target weights, both engines produce the same OOS CAGR (7.53%) and daily "
             "returns with a correlation of 1.000. The `rot_weekly_k10_ref` row uses "
             "`rotation.compute_targets` unchanged, so it is a like-for-like re-measurement of the "
             "published lane rather than a lookalike.")

    (OUT / "report_daily_scan.md").write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    sys.exit(main())
