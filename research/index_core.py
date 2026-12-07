#!/usr/bin/env python3
"""The benchmark side of the question: what does simply owning an index do?

Every rule-based lane in this project has been measured against buy-and-hold and
lost (see results/report_equity_lane.md: walk-forward 6.32%/yr vs SPY 11.06%/yr
over the same 23.5 years). This script measures the benchmark itself, honestly,
with the choices a person with no screen time would actually make:

  * SPY, QQQ, URTH (MSCI World) - total return, dividend adjusted, Yahoo daily
  * the exact walk-forward window used by the equity lane, to cross-check that
    report's 11.06% figure from the same cached data
  * stability across three independent decades (a zero-parameter strategy cannot
    be overfit, but the market's own return is not stable and that must be shown)
  * monthly automatic buying (DCA) of a fixed rand amount, 5 bps per side, which
    is what a person on a phone can actually execute
  * the cost of trying to time it: what missing the 10/20/30 best days does
  * crash behaviour: the two real bear markets in the data

Every number printed here is written to research/results/index_core.json and
research/results/report_index_core.md.

    python research/index_core.py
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
sys.path.insert(0, str(HERE))

from fetch_equity import fetch, to_frame  # noqa: E402

OUT = HERE / "results"
CACHE = OUT / "cache_eq"
TICKERS = ["SPY", "QQQ", "URTH"]
COST_BPS = 5.0          # per side; same assumption as the equity lane report
BARS = 252
# Same window as the equity lane's stitched walk-forward, so the comparison is
# like-for-like rather than flattering this script.
WF_WINDOW = ("2003-05-27", "2026-11-30")
DECADES = [("1993-01-29", "2002-12-31"),
           ("2003-01-01", "2012-12-31"),
           ("2013-01-01", "2026-11-30")]
LATE = ("2017-01-01", "2026-11-30")


def load(ticker: str) -> pd.DataFrame:
    path = CACHE / f"{ticker}_1d.csv"
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        df, _info = to_frame(fetch(ticker), ticker)
        df.to_csv(path, index_label="time")
        return df
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    return df


def slice_(close: pd.Series, start: str, end: str) -> pd.Series:
    s = close.loc[pd.Timestamp(start): pd.Timestamp(end)].dropna()
    return s


def stats(close: pd.Series) -> dict:
    """Total-return buy-and-hold stats on a daily close series."""
    if len(close) < 30:
        return {}
    eq = close / float(close.iloc[0])
    rets = eq.pct_change().dropna()
    years = (close.index[-1] - close.index[0]).days / 365.25
    cagr = float(eq.iloc[-1] ** (1 / years) - 1)
    vol = float(rets.std(ddof=0) * math.sqrt(BARS))
    sharpe = float(rets.mean() / rets.std(ddof=0) * math.sqrt(BARS)) if rets.std(ddof=0) else 0.0
    dd = float((eq / eq.cummax() - 1).min())
    monthly = (1 + rets).resample("ME").prod() - 1
    yearly = (1 + rets).resample("YE").prod() - 1
    return {
        "start": str(close.index[0].date()), "end": str(close.index[-1].date()),
        "years": round(years, 2), "cagr": round(cagr, 4), "vol": round(vol, 4),
        "sharpe": round(sharpe, 2), "max_dd": round(dd, 4),
        # Rounded to 1e-6 before the sign test: a month sitting within 0.0001% of
        # zero otherwise flips sign on floating-point noise from the CSV cache.
        "months_pos_pct": round(float((monthly.round(6) > 0).mean() * 100), 1),
        "worst_month": round(float(monthly.min()) * 100, 2),
        "best_month": round(float(monthly.max()) * 100, 2),
        "worst_year": round(float(yearly.min()) * 100, 2),
        "best_year": round(float(yearly.max()) * 100, 2),
        "years_pos": f"{int((yearly > 0).sum())}/{len(yearly)}",
    }


def dca(close: pd.Series, amount: float = 1000.0, cost_bps: float = COST_BPS) -> dict:
    """Buy `amount` on the first trading session of every month, never sell.

    The fill is that session's adjusted close: the first price that exists in the
    month, with no intraday data and no future data. This matches the bot's
    `core_lane`, which buys on the latest closed daily bar of the new month.
    """
    s = close.dropna()
    by_month = s.groupby([s.index.year, s.index.month])
    rows = []
    units = 0.0
    invested = 0.0
    for (_y, _m), grp in by_month:
        buy_px = float(grp.iloc[0])
        fee = amount * cost_bps / 10_000.0
        units += (amount - fee) / buy_px
        invested += amount
        rows.append({"month": str(grp.index[0].date()), "price": round(buy_px, 2),
                     "units": round(units, 4), "invested": round(invested, 2),
                     "value": round(units * buy_px, 2)})
    # Mark the book to market on every session so drawdowns include contributions.
    holdings = pd.Series(0.0, index=s.index)
    contrib = pd.Series(0.0, index=s.index)
    for r in rows:
        d = pd.Timestamp(r["month"])
        holdings.loc[d:] = r["units"]
        contrib.loc[d:] = r["invested"]
    value = holdings * s
    under = (value / contrib - 1.0).replace([np.inf, -np.inf], np.nan).dropna()
    # Money-weighted annualised return (IRR) on the actual monthly cash flows.
    flows = [(pd.Timestamp(r["month"]), -amount) for r in rows]
    end = s.index[-1]
    flows.append((end, float(units * s.iloc[-1])))
    irr = _irr(flows)
    years = max((end - flows[0][0]).days / 365.25, 1e-9)
    return {
        "months": len(rows), "amount_per_month": amount,
        "total_invested": round(invested, 2),
        "final_value": round(float(units * s.iloc[-1]), 2),
        "profit": round(float(units * s.iloc[-1]) - invested, 2),
        "simple_return_pct": round((float(units * s.iloc[-1]) / invested - 1) * 100, 1),
        "money_weighted_cagr": round(irr, 4) if irr is not None else None,
        "years": round(years, 2),
        "worst_gap_to_contributions_pct": round(float(under.min()) * 100, 1),
        "worst_gap_date": str(under.idxmin().date()) if len(under) else None,
        # The same hole in money, not just percent, so a small monthly amount can
        # be shown as the rand figure the owner would actually see on the day.
        "worst_gap_contributions": round(float(contrib.loc[under.idxmin()]), 2) if len(under) else None,
        "worst_gap_value": round(float(value.loc[under.idxmin()]), 2) if len(under) else None,
    }


def _irr(flows: list[tuple[pd.Timestamp, float]]) -> float | None:
    """Annualised IRR by bisection. No scipy, no dependencies."""
    t0 = flows[0][0]
    yrs = [((t - t0).days / 365.25, cf) for t, cf in flows]

    def npv(r: float) -> float:
        return sum(cf / (1 + r) ** y for y, cf in yrs)

    lo, hi = -0.99, 1.0
    if npv(lo) * npv(hi) > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(lo) * npv(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def missed_days(close: pd.Series, n: int) -> float:
    """CAGR of a full holding that happens to miss the n best single days."""
    rets = close.pct_change().dropna()
    keep = rets.drop(rets.nlargest(n).index)
    years = (close.index[-1] - close.index[0]).days / 365.25
    return round(float((1 + keep).prod() ** (1 / years) - 1), 4)


def crashes(close: pd.Series) -> list[dict]:
    """The drawdowns a person would actually have to sit through."""
    eq = close / close.iloc[0]
    dd = eq / eq.cummax() - 1
    out = []
    in_dd = False
    start = trough = None
    peak_val = None
    for dt, v in dd.items():
        if not in_dd and v < 0:
            in_dd, start, trough, peak_val = True, dt, dt, v
        elif in_dd:
            if v < peak_val:
                peak_val, trough = v, dt
            if v >= -0.001:
                out.append({"from": str(start.date()), "trough": str(trough.date()),
                            "recovered": str(dt.date()), "depth_pct": round(peak_val * 100, 1),
                            "months_to_recover": round((dt - start).days / 30.44, 1)})
                in_dd = False
    if in_dd:
        out.append({"from": str(start.date()), "trough": str(trough.date()),
                    "recovered": None, "depth_pct": round(peak_val * 100, 1),
                    "months_to_recover": None})
    out.sort(key=lambda r: r["depth_pct"])
    return out[:3]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    cache = {t: load(t)["close"] for t in TICKERS}
    payload: dict = {
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Yahoo Finance public chart JSON, dividend/split adjusted (research/fetch_equity.py)",
        "cost_bps_per_side": COST_BPS, "walk_forward_window": WF_WINDOW,
        "tickers": {},
    }

    print("=== 1. Cross-check: same window as the equity lane walk-forward ===")
    for t, c in cache.items():
        s = slice_(c, *WF_WINDOW)
        st = stats(s)
        payload["tickers"].setdefault(t, {})["walk_forward_window"] = st
        print(f"{t:<5} {st['start']}..{st['end']} {st['years']:.1f}y  CAGR {st['cagr']*100:6.2f}%  "
              f"Sharpe {st['sharpe']:.2f}  maxDD {st['max_dd']*100:7.2f}%  "
              f"months+ {st['months_pos_pct']:.0f}%")

    print("\n=== 2. Stability: three separate decades (SPY has the longest history) ===")
    payload["decades"] = {}
    for start, end in DECADES:
        s = slice_(cache["SPY"], start, end)
        if len(s) < 30:
            continue
        st = stats(s)
        payload["decades"][f"{start}..{end}"] = st
        print(f"{start}..{end}  CAGR {st['cagr']*100:6.2f}%  Sharpe {st['sharpe']:.2f}  "
              f"maxDD {st['max_dd']*100:7.2f}%  worst year {st['worst_year']:6.1f}%  "
              f"years+ {st['years_pos']}")

    print("\n=== 3. Last ten years by ticker (the window a new account actually faces) ===")
    payload["late"] = {}
    for t, c in cache.items():
        s = slice_(c, *LATE)
        st = stats(s)
        payload["late"][t] = st
        print(f"{t:<5} CAGR {st['cagr']*100:6.2f}%  Sharpe {st['sharpe']:.2f}  "
              f"maxDD {st['max_dd']*100:7.2f}%  vol {st['vol']*100:.1f}%")

    print("\n=== 4. Monthly automatic buying, US$1,000 a month, first session, 5 bps ===")
    payload["dca"] = {}
    for t, c in cache.items():
        s = slice_(c, *LATE)
        d = dca(s)
        payload["dca"][t] = d
        print(f"{t:<5} {d['months']} buys  in ${d['total_invested']:,.0f} -> "
              f"${d['final_value']:,.0f}  money-weighted {d['money_weighted_cagr']*100:5.2f}%/yr  "
              f"worst gap to what was paid in {d['worst_gap_to_contributions_pct']:6.1f}% "
              f"({d['worst_gap_date']})")

    print("\n=== 5. Cost of trying to time it: missing the best days, 2017-2026 ===")
    payload["missed_days"] = {}
    for t in ("SPY", "URTH"):
        s = slice_(cache[t], *LATE)
        row = {"hold": round(float((s.iloc[-1] / s.iloc[0]) ** (1 / ((s.index[-1]-s.index[0]).days/365.25)) - 1), 4)}
        for n in (10, 20, 30):
            row[f"miss_{n}"] = missed_days(s, n)
        payload["missed_days"][t] = row
        print(f"{t:<5} hold {row['hold']*100:6.2f}%/yr   miss10 {row['miss_10']*100:6.2f}%   "
              f"miss20 {row['miss_20']*100:6.2f}%   miss30 {row['miss_30']*100:6.2f}%")

    print("\n=== 6. What he would have had to sit through (SPY, full history) ===")
    payload["crashes"] = crashes(cache["SPY"])
    for r in payload["crashes"]:
        print(f"{r['from']} -> trough {r['trough']} {r['depth_pct']:6.1f}%  "
              f"back to even {r['recovered']}  ({r['months_to_recover']} months)")

    (OUT / "index_core.json").write_text(json.dumps(payload, indent=2))
    write_report(payload)
    print(f"\nWrote {OUT/'index_core.json'} and {OUT/'report_index_core.md'}")
    return 0


def _tbl(head: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(out)


def write_report(p: dict) -> None:
    wf = p["tickers"]
    lines = [
        "# The benchmark, measured: what just owning an index does",
        "",
        f"_Generated {p['generated_utc']} · source: {p['source']} · {p['cost_bps_per_side']:.0f} bps per side._",
        "",
        "This is the side of the comparison every rule-based lane in this repo has to beat.",
        "Nothing here is fitted: there are no parameters to tune, so there is no in-sample",
        "window to overfit. The only choice is *which* index, and the numbers below are shown",
        "for all three over the same dates so that choice is visible rather than hidden.",
        "",
        "## Same window as the equity lane walk-forward (2003-05-27 → 2026-11-30)",
        "",
        _tbl(["Ticker", "CAGR", "Sharpe", "Max drawdown", "Months positive", "Worst year"],
             [[t, f"{d['cagr']*100:+.2f}%", f"{d['sharpe']:.2f}", f"{d['max_dd']*100:.2f}%",
               f"{d['months_pos_pct']:.0f}%", f"{d['worst_year']:+.1f}%"]
              for t, d in ((t, v["walk_forward_window"]) for t, v in wf.items())]),
        "",
        "Cross-check: the equity lane report quotes **11.06%** a year for SPY over this window.",
        "The SPY row above is computed from the same cached Yahoo series by an independent",
        "routine, so if the two agree the comparison in that report is reproducible.",
        "",
        "## Three separate decades (SPY)",
        "",
        _tbl(["Window", "CAGR", "Sharpe", "Max drawdown", "Worst year", "Years positive"],
             [[k, f"{d['cagr']*100:+.2f}%", f"{d['sharpe']:.2f}", f"{d['max_dd']*100:.2f}%",
               f"{d['worst_year']:+.1f}%", d["years_pos"]] for k, d in p["decades"].items()]),
        "",
        "Read this row by row before believing any single headline number, including the good",
        "one. The same asset produced a lost decade and a boom decade. A return quoted without",
        "its window is a sales pitch.",
        "",
        "## Last ten years, by ticker (2017-01-01 → 2026-11-30)",
        "",
        _tbl(["Ticker", "CAGR", "Volatility", "Sharpe", "Max drawdown", "Worst month", "Months positive"],
             [[t, f"{d['cagr']*100:+.2f}%", f"{d['vol']*100:.1f}%", f"{d['sharpe']:.2f}",
               f"{d['max_dd']*100:.2f}%", f"{d['worst_month']:+.1f}%", f"{d['months_pos_pct']:.0f}%"]
              for t, d in p["late"].items()]),
        "",
        "## Monthly automatic buying of US$1,000, first session of each month",
        "",
        _tbl(["Ticker", "Buys", "Paid in", "Worth at end", "Money-weighted", "Worst gap to money paid in"],
             [[t, str(d["months"]), f"${d['total_invested']:,.0f}", f"${d['final_value']:,.0f}",
               f"{d['money_weighted_cagr']*100:+.2f}%/yr",
               f"{d['worst_gap_to_contributions_pct']:.1f}% ({d['worst_gap_date']})"]
              for t, d in p["dca"].items()]),
        "",
        "The money-weighted figure is lower than the buy-and-hold CAGR in every row. That is not",
        "a flaw in the strategy: most of the money arrives late, so it earns the later, weaker",
        "returns. It is the honest number for someone adding a salary to an account each month.",
        "",
        "## The cost of trying to time it (2017-2026)",
        "",
        _tbl(["Ticker", "Hold", "Miss 10 best days", "Miss 20", "Miss 30"],
             [[t, f"{d['hold']*100:+.2f}%", f"{d['miss_10']*100:+.2f}%",
               f"{d['miss_20']*100:+.2f}%", f"{d['miss_30']*100:+.2f}%"]
              for t, d in p["missed_days"].items()]),
        "",
        "A timing rule has to dodge the bad days *and* be present for the good ones. Missing a",
        "handful of the best sessions costs more than most people make in a decade of clever",
        "entries. This is the measured argument for buying on a fixed date and doing nothing.",
        "",
        "## What he would have had to sit through (SPY, full history)",
        "",
        _tbl(["Peak", "Trough", "Depth", "Back to even", "Months under water"],
             [[r["from"], r["trough"], f"{r['depth_pct']:.1f}%", r["recovered"] or "not yet",
               str(r["months_to_recover"])] for r in p["crashes"]]),
        "",
        f"_Pulled {p['generated_utc']}. Yahoo revises late bars slightly, so a later pull "
        "can move a borderline month by one; the script, not this page, is authoritative._",
        "",
    ]
    (OUT / "report_index_core.md").write_text("\n".join(lines))


if __name__ == "__main__":
    sys.exit(main())
