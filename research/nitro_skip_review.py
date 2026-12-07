#!/usr/bin/env python3
"""After the session: what did the setups we declined actually do?

Jason's question, in his own words, is the right one: the lane watched the
market, took nothing, and if price then ran it should be possible to go back,
find out whether the refusal was right, and see a pattern before changing
anything.

This script does the going back. For one session it takes every setup the rules
formed, works out whether the bias gate would have allowed it, and then -- for
the ones that were refused -- replays the trade the rules would have produced:
the same DIRECT entry on the first close through candle 2's level, the same
target at candle 1's opposite extreme, the same 1.5R stop, the same flat at
13:00 ET, and the same "a bar that touches both is a stop" pessimism.

It reads `paper/nitro_skips.jsonl` when the lane has written it (from the next
session onwards) and otherwise reconstructs the same setups from bars, so
today's session can be graded too. Either way the numbers come from the rules
in `nitro_crt.py`, not from a second copy of them.

Cost is charged as a round trip on the notional, converted to R with the trade's
own risk:

    cost_r = bps / 10_000 * entry / risk

so a tight stop pays more R for the same spread. The headline is
``cost_model.DEFAULT_ROUND_TRIP_BPS`` (the measured 4 bps) and every level in
``cost_model.SWEEP`` is printed alongside, including the old 64 bps -- the point
is to see where the answer changes, not to pick the cost that suits it.

    python research/nitro_skip_review.py                  # today, ET
    python research/nitro_skip_review.py --day 2026-12-07
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, time as _time
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cost_model                                # noqa: E402
import nitro_crt as nitro                      # noqa: E402

ET = ZoneInfo("America/New_York")
OUT = Path(__file__).resolve().parent / "results"
SKIPS = ROOT / "paper" / "nitro_skips.jsonl"
URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{s}"
       "?interval={i}&range={r}&includePrePost=false")
UA = "Mozilla/5.0 (crypto-paper-bot; skip review, read-only)"
SYMBOLS = ["QQQ", "SPY", "GLD", "DIA"]
FUTURES = {"QQQ": "MNQ", "SPY": "MES", "GLD": "MGC", "DIA": "MYM"}

#: The rules exactly as they ship. Never edited here -- if this drifts from
#: `nitro.DEFAULTS` the review is measuring a different strategy.
RULES = {**nitro.DEFAULTS, "no_bias_policy": "SKIP"}


def fetch(symbol: str, interval: str = "1m", rng: str = "5d") -> pd.DataFrame:
    import urllib.request
    req = urllib.request.Request(URL.format(s=symbol, i=interval, r=rng),
                                 headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=45) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    res = payload["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame({"open": q["open"], "high": q["high"], "low": q["low"],
                       "close": q["close"], "volume": q["volume"]},
                      index=pd.to_datetime(res["timestamp"], unit="s", utc=True))
    return df.dropna().tz_convert(ET)


def day_bars(m1: pd.DataFrame, day: date) -> pd.DataFrame:
    start = pd.Timestamp(datetime.combine(day, _time(9, 30)), tz=ET)
    flat = pd.Timestamp(datetime.combine(day, _time(13, 0)), tz=ET)
    return m1.loc[(m1.index >= start) & (m1.index < flat)]


COSTS = (0.0,) + tuple(cost_model.SWEEP)


def grade(entry: float, stop: float, target: float, side: str, entry_at, session: pd.DataFrame,
          flat_at: pd.Timestamp, risk: float) -> dict:
    """Replay one would-be trade to the flat, and score it at every cost level.

    The risk is a price distance, so the same spread costs a different amount of
    R on every trade: halve the stop and the round trip doubles in R. That is
    why every level is kept rather than one -- at 64 bps the answer is decided
    by the venue assumption, and at zero it is decided by the rules alone.
    """
    out = nitro.walk_exit(session, entry_at, side, entry, stop, target, flat_at)
    direction = 1.0 if side == "long" else -1.0
    gross_r = direction * (float(out["exit"]) - entry) / risk
    row = {"outcome": out["why"], "exit": round(float(out["exit"]), 4),
           "exit_at": str(out["exit_at"]), "gross_r": round(gross_r, 3)}
    for bps in COSTS:
        cost_r = bps / 10_000.0 * entry / risk
        row[f"cost_r_{bps:g}"] = round(cost_r, 3)
        row[f"net_r_{bps:g}"] = round(gross_r - cost_r, 3)
    row["net_r_64"] = round(gross_r - 64.0 / 10_000.0 * entry / risk, 3)
    return row


def setups_of(session: pd.DataFrame, h1: pd.DataFrame, day: date,
              cfg: dict | None = None) -> list[dict]:
    """Every three-candle setup the rules formed, with what the rules would do.

    Mirrors the order inside ``plan_session`` -- detector, candle-3 window,
    bias, trigger -- but classifies instead of deciding. A setup whose bias
    agreed is ``allowed``; the rest are rendered by reason.
    """
    conf = {**RULES, **(cfg or {})}
    start, flat = nitro.session_window(day, conf)
    cutoff = pd.Timestamp(datetime.combine(day, nitro._hm(conf["session"]["entry_cutoff"])), tz=ET)
    rows: list[dict] = []
    open_bias = nitro.bias_state(h1, start, conf)["state"]
    # With SKIP, a session that starts with no bias refuses every setup, whatever
    # its own direction. The lane did that today, so the review must too.
    no_bias = open_bias == "NONE" and conf["no_bias_policy"] == "SKIP"
    for tf in conf["setup_timeframes"]:
        bars = nitro.resample(session, int(tf))
        if len(bars) < 3:
            continue
        for i in range(2, len(bars)):
            setup = nitro.crt(bars.iloc[i - 2:i])
            if setup is None:
                continue
            bias = nitro.bias_state(h1, setup.c3_start, conf)
            want = "BULL" if setup.side == "long" else "BEAR"
            row = {"timeframe": int(tf), "side": setup.side,
                   "c3_start": str(setup.c3_start), "c3_end": str(setup.c3_end),
                   "level": round(float(setup.level), 4), "tp": round(float(setup.target), 4),
                   "bias": bias["state"], "bias_level": bias.get("level"),
                   "bias_at": bias.get("at"), "in_window": not (
                       setup.c3_start < start or setup.c3_end > cutoff)}
            if not row["in_window"]:
                row["reason"] = "session"
                rows.append(row)
                continue
            refused = no_bias or bias["state"] != want
            hit = nitro.trigger(session, setup, conf["entry_style"])
            row["triggered"] = hit is not None
            row["refused_by_bias"] = refused
            entry = None
            if hit is not None:
                after = session.loc[session.index > hit["at"]]
                if not after.empty:
                    entry = float(after["open"].iloc[0])
                    geom = nitro.stop_and_target(entry, setup, float(conf["target_r"]))
                    if geom["ok"]:
                        row.update(entry=round(entry, 4),
                                   stop=round(float(geom["stop"]), 4),
                                   risk=round(float(geom["risk"]), 4),
                                   risk_pct=round(float(geom["risk"]) / entry * 100.0, 4),
                                   entry_at=str(after.index[0]))
            if no_bias:
                row["reason"] = "no bias"
            elif refused:
                row["reason"] = "wrong direction"
            elif not row["triggered"] or entry is None:
                row["reason"] = "no entry"
            elif nitro.chop_score(session.loc[session.index <= hit["at"]], conf)["reject"]:
                row["reason"] = "chop"
            elif row.get("risk_pct", 0.0) < float(conf["min_stop_pct"]):
                row["reason"] = "stop too tight"
            else:
                row["reason"] = "would have traded"
            if entry is not None and row["reason"] in ("wrong direction", "would have traded"):
                row.update(grade(entry, float(row["stop"]), float(setup.target),
                                 setup.side, after.index[0], session, flat, float(row["risk"])))
            rows.append(row)
    return rows


def from_log(day: date, session: pd.DataFrame, flat: pd.Timestamp) -> list[dict]:
    """Grade the records the lane wrote, if it has any for this day."""
    if not SKIPS.exists():
        return []
    rows = []
    for line in SKIPS.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("day") != day.isoformat() or not rec.get("entry") or not rec.get("stop"):
            continue
        risk = float(rec.get("risk") or 0.0)
        if risk <= 0:
            continue
        row = {"timeframe": rec.get("timeframe"), "side": rec.get("setup_side"),
               "c3_start": rec.get("c3_start"), "level": rec.get("level"),
               "tp": rec.get("tp"), "bias": rec.get("bias"), "reason": rec.get("reason"),
               "market": rec.get("market"), "triggered": rec.get("triggered"),
               "entry": rec["entry"], "stop": rec["stop"], "risk": risk,
               "entry_at": rec.get("entry_at")}
        row["market"] = rec.get("market")
        row.update(grade(float(rec["entry"]), float(rec["stop"]), float(rec["tp"]),
                         str(rec["setup_side"]), pd.Timestamp(rec.get("entry_at") or rec["c3_start"]),
                         session, flat, risk))
        rows.append(row)
    return rows


def summarise(rows: list[dict], key: str,
              cost_key: str = f"net_r_{cost_model.DEFAULT_ROUND_TRIP_BPS:g}") -> dict:
    out: dict = {}
    for row in rows:
        k = str(row.get(key))
        slot = out.setdefault(k, {"n": 0, "target": 0, "stop": 0, "flat": 0, "sum_r": 0.0})
        slot["n"] += 1
        if row.get("outcome") == "target":
            slot["target"] += 1
        elif row.get("outcome") == "stop":
            slot["stop"] += 1
        elif row.get("outcome"):
            slot["flat"] += 1
        slot["sum_r"] = round(slot["sum_r"] + float(row.get(cost_key) or 0.0), 2)
    for slot in out.values():
        slot["avg_r"] = round(slot["sum_r"] / slot["n"], 3) if slot["n"] else 0.0
        slot["hit_rate"] = round(slot["target"] / slot["n"], 3) if slot["n"] else 0.0
    return out


def live_rules(path: Path | None = None) -> dict:
    """The rules as config.json runs them, not the module defaults.

    The lane trades config.json's nitro block -- a 0.25% stop floor, not the
    0.05% the module defaults to -- so a review that used the defaults would
    grade setups the lane never had a chance to take.
    """
    try:
        raw = json.loads(Path(path or ROOT / "config.json").read_text())
    except (OSError, ValueError):
        return {}
    return (raw or {}).get("nitro") or {}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="grade the setups the lane declined")
    ap.add_argument("--day", default=None, help="YYYY-MM-DD (default: today, ET)")
    ap.add_argument("--symbols", default=",".join(SYMBOLS))
    ap.add_argument("--cost-bps", type=float, default=cost_model.DEFAULT_ROUND_TRIP_BPS,
                    help="round-trip bps for the headline; the sweep is always printed")
    args = ap.parse_args(argv)
    day = date.fromisoformat(args.day) if args.day else datetime.now(ET).date()
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

    flat = pd.Timestamp(datetime.combine(day, _time(13, 0)), tz=ET)
    rules = live_rules()
    rows: list[dict] = []
    for sym in symbols:
        try:
            m1 = fetch(sym, "1m", "5d")
            h1 = fetch(sym, "1h", "730d")
        except Exception as exc:
            print(f"{sym}: data failed ({type(exc).__name__}: {exc})")
            continue
        session = day_bars(m1, day)
        if session.empty:
            print(f"{sym}: no 1-minute bars for {day}")
            continue
        logged = [r for r in from_log(day, session, flat) if r.get("market") == sym]
        found = setups_of(session, h1, day, rules)
        for r in found:
            r["market"] = sym
        rows += logged or found
        print(f"{sym}: {len(found)} setup(s) formed, {len(logged)} in the skip log")

    graded = [r for r in rows if r.get("outcome") and r.get("reason") == "wrong direction"]
    counted: dict = {}
    for r in rows:
        slot = counted.setdefault(str(r.get("reason")), {"setups": 0, "triggered": 0})
        slot["setups"] += 1
        slot["triggered"] += 1 if r.get("triggered") else 0
    payload = {
        "day": day.isoformat(),
        "generated_at": datetime.now(ET).isoformat(timespec="seconds"),
        "source": "bars",
        "cost_bps": list(COSTS),
        "default_cost_bps": cost_model.DEFAULT_ROUND_TRIP_BPS,
        "rules": {k: rules.get(k) for k in ("no_bias_policy", "entry_style", "target_r",
                                            "min_stop_pct", "max_trades_per_day", "session")},
        "setups": len(rows),
        "triggered_setups": [{k: r.get(k) for k in
                              ("market", "timeframe", "side", "reason", "entry_at", "entry",
                               "stop", "tp", "risk_pct", "outcome", "gross_r",
                               f"net_r_{cost_model.DEFAULT_ROUND_TRIP_BPS:g}")}
                             for r in rows if r.get("entry")],
        "reasons": counted,
        "by_reason": summarise([r for r in rows if r.get("outcome")], "reason"),
        "by_market": summarise(graded, "market"),
        "by_bias": summarise(graded, "bias"),
        "by_side": summarise(graded, "side"),
        "graded": graded,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "nitro_skip_review.json").write_text(json.dumps(payload, indent=1))

    print(f"\n{day}: {len(rows)} setups formed {counted}")
    if not graded:
        print("nothing to grade -- no declined setup was triggered today")
        return 0
    wins = sum(1 for r in graded if r["outcome"] == "target")
    print(f"refused for direction, and actually triggered: {len(graded)} "
          f"({wins} would have hit target, {len(graded) - wins} stopped)")
    bps = float(args.cost_bps)
    for r in graded:
        print(f"  {r['market']:<4} {r['side']:<5} {r['timeframe']}m  entry {r['entry']:.2f}  "
              f"risk {r['risk_pct']:.3f}%  {r['outcome']:<6}  gross {r['gross_r']:+.2f}R  "
              f"net@4bps {float(r.get('net_r_4') or 0):+.2f}R")
    for level in COSTS:
        total = sum(float(r.get(f"net_r_{level:g}") or 0.0) for r in graded)
        per = total / len(graded)
        mark = "  <- headline" if float(level) == bps else ""
        print(f"  after {level:g} bps round trip: {total:+.2f}R total, {per:+.2f}R per trade{mark}")
    for key in ("by_side", "by_market", "by_bias"):
        print(f"  {key}: {payload[key]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
