"""The one live lane: Nitro CRT, paper only, inside a single intraday job.

A 1-minute entry cannot be served by a 5-minute cron tick: GitHub's scheduled
workflows are best-effort and routinely 5-20 minutes late. So the workflow
starts shortly before the New York open and this process runs its own loop:
poll the closed 1-minute bars, re-plan the session, book what the rules say,
manage what is open, write the journal, and stop at the session cutoff.

Nothing here sends a broker order. It keeps its own paper book, marked to real
bars, and the Alpaca crypto client is never constructed. Every guard in
execution.Engine still applies to every entry.

Late start: if the process begins after the open it has not seen, it logs that
and does nothing for the day. Trading into the middle of a session whose open
it missed is how a bot takes a setup it never validated.

    python nitro_crt_lane.py            # one loop for today's session
    python nitro_crt_lane.py --once     # a single evaluation, written to state
    python nitro_crt_lane.py --dry-run  # one evaluation, nothing written
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import execution
import guard
import nitro_crt as nitro

ET = ZoneInfo("America/New_York")
STATE_PATH = Path("state/nitro_crt.json")
JOURNAL_PATH = Path("paper/nitro_crt_journal.jsonl")
SKIPS_PATH = Path("paper/nitro_skips.jsonl")
EQUITY_PATH = Path("paper/nitro_crt_equity.csv")
SUMMARY_PATH = Path("paper/summary.txt")
CALENDAR_PATH = Path("calendar_us.json")

URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{s}"
       "?interval={i}&range={r}&includePrePost=false")
UA = "Mozilla/5.0 (crypto-paper-bot; nitro lane, one request per symbol)"

DEFAULTS = {
    "enabled": True,
    "mode": "measure",                 # labelled in the daily line
    "symbols": {"QQQ": "MNQ", "SPY": "MES", "GLD": "MGC", "DIA": "MYM"},
    "initial_equity": 100_000.0,
    "risk_per_trade_pct": 0.75,
    "max_position_pct": 25.0,
    "max_notional_usd": 25_000.0,
    "max_exposure_pct": 50.0,
    "measured_net_edge_bps": 0.0,
    "costs": {"fee_bps": 0.0, "slip_bps": 1.0, "spread_bps": 5.0},
    "session": {"start": "09:30", "entry_cutoff": "12:00", "flat": "13:00"},
}


def _now_et() -> datetime:
    return datetime.now(timezone.utc).astimezone(ET)


def _conf(cfg: dict | None) -> dict:
    raw = (cfg or {}).get("nitro") or {}
    conf = {**DEFAULTS, **{k: v for k, v in raw.items() if k != "costs"}}
    conf["costs"] = {**DEFAULTS["costs"], **(raw.get("costs") or {})}
    return conf


# --------------------------------------------------------------------------- #
# data
# --------------------------------------------------------------------------- #

def fetch_bars(symbol: str, interval: str, rng: str) -> pd.DataFrame:
    req = urllib.request.Request(URL.format(s=symbol, i=interval, r=rng),
                                 headers={"User-Agent": UA})
    last = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            res = payload["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            df = pd.DataFrame({"open": q["open"], "high": q["high"], "low": q["low"],
                               "close": q["close"], "volume": q["volume"]},
                              index=pd.to_datetime(res["timestamp"], unit="s", utc=True))
            return df.dropna()
        except Exception as exc:
            last = exc
            if attempt == 0:
                time.sleep(2.0)
    raise RuntimeError(f"{symbol} {interval}: {type(last).__name__}: {last}")


def calendar() -> dict:
    """Checked-in data only. A missing file leaves the gate permissive and loud."""
    try:
        return json.loads(CALENDAR_PATH.read_text())
    except (OSError, ValueError):
        return {}


# --------------------------------------------------------------------------- #
# state
# --------------------------------------------------------------------------- #

def load(path: Path | None = None) -> dict:
    p = Path(path or STATE_PATH)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"{p} unreadable ({type(exc).__name__}) -- refusing to trade") from exc
    return data if isinstance(data, dict) else {}


def save(state: dict, path: Path | None = None) -> None:
    p = Path(path or STATE_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = _now_et().isoformat(timespec="seconds")
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True, default=str))
    tmp.replace(p)


def _fresh(conf: dict) -> dict:
    return {"version": 1, "equity": float(conf["initial_equity"]),
            "initial_equity": float(conf["initial_equity"]),
            "peak": float(conf["initial_equity"]), "day": None,
            "day_start_equity": float(conf["initial_equity"]),
            "started": None,             "trades": 0, "wins": 0, "open": {}, "done": [],
            "engine": {}, "last_line": "", "late_days": [],
            "no_session": {}}


# --------------------------------------------------------------------------- #
# the loop
# --------------------------------------------------------------------------- #

def _engine(cfg: dict | None, state: dict, conf: dict, day) -> execution.Engine:
    base = dict((cfg or {}).get("engine") or {})
    base.update({
        "allow_short": True,                 # ETFs can be shorted; spot crypto could not
        "measurement_mode": conf["mode"] == "measure",
        "max_notional_usd": float(conf["max_notional_usd"]),
        "max_exposure_pct": float(conf["max_exposure_pct"]),
        "max_open_positions": len(conf["symbols"]),
        "risk_per_trade_pct": float(conf["risk_per_trade_pct"]),
        "max_position_pct": float(conf["max_position_pct"]),
        "costs": dict(conf["costs"]),
        "strategies": {"orb": False, "crt": False},
    })
    lane_cfg = {"engine": base, "risk_per_trade_pct": float(conf["risk_per_trade_pct"]),
                "max_position_pct": float(conf["max_position_pct"]),
                "max_open_positions": len(conf["symbols"])}
    return execution.Engine(lane_cfg, state, equity=float(state["equity"]), log=None, day=day)


def _session_state(conf: dict, now: datetime, state: dict) -> tuple[bool, str]:
    """(may_trade_today, reason). Timing gates live here, not in the rules."""
    day = now.date()
    if day.weekday() >= 5:
        return False, "weekend"
    start = pd.Timestamp(datetime.combine(day, nitro._hm(conf["session"]["start"])), tz=ET)
    flat = pd.Timestamp(datetime.combine(day, nitro._hm(conf["session"]["flat"])), tz=ET)
    if now >= flat.to_pydatetime():
        return False, "session over"
    late_by = (now - start.to_pydatetime()).total_seconds()
    if late_by > 300 and state.get("day") != day.isoformat():
        return False, f"late start ({int(late_by // 60)}m after the open) -- standing down"
    return True, ""


def poll_once(cfg: dict | None, state: dict | None = None, now: datetime | None = None,
              log=None, write: bool = True) -> dict:
    """One pass: fetch, plan, book, manage. Returns the state."""
    conf = _conf(cfg)
    now = (now or _now_et()).astimezone(ET)
    state = state if state is not None else (load() or _fresh(conf))
    for key, value in _fresh(conf).items():
        state.setdefault(key, value)
    if state.get("started") is None:
        state["started"] = now.date().isoformat()

    ok, why = _session_state(conf, now, state)
    if not ok:
        state["last_line"] = f"NITRO {why}"
        # A weekday whose session never opened must leave a mark, or the day is
        # a silent gap in the record. The day marker is left alone on purpose:
        # moving it would let a late job start trading mid-session.
        today = now.date()
        if why != "weekend" and state.get("day") != today.isoformat():
            state.setdefault("no_session", {}).setdefault(today.isoformat(), why)
        if log:
            log(f"NITRO {why}")
        if write:
            save(state)
        return state

    day = now.date()
    if state.get("day") != day.isoformat():
        state["day"] = day.isoformat()
        state["day_start_equity"] = float(state["equity"])

    start = pd.Timestamp(datetime.combine(day, nitro._hm(conf["session"]["start"])), tz=ET)
    flat = pd.Timestamp(datetime.combine(day, nitro._hm(conf["session"]["flat"])), tz=ET)
    eng = _engine(cfg, state, conf, day)
    skipped: list[str] = []
    seen_bias = "NONE"
    seen_skips = _skip_keys()

    for symbol in conf["symbols"]:
        try:
            m1 = nitro.closed_only(fetch_bars(symbol, "1m", "1d"), now)
            h1 = nitro.closed_only(fetch_bars(symbol, "1h", "730d"), now)
        except Exception as exc:
            if log:
                log(f"NITRO {symbol}: data failed ({exc})")
            continue
        session = m1.loc[m1.index >= start]
        if session.empty:
            continue
        plan = nitro.plan_session(session, h1, day, conf, calendar())
        seen_bias = plan.bias.get("state", "NONE")
        skipped += [s["code"] for s in plan.skips]
        # Every declined setup keeps its levels in the skip log. This is a
        # write, never a read: the plan above is already final.
        _log_skips(plan, symbol, conf, seen_skips, now=now)

        for trade in plan.trades:
            key = trade["setup"]
            if key in state["done"] or key in state["open"]:
                continue
            if trade["entry_at"].to_pydatetime() > now:
                continue
            notional, _ = eng.size_position(state["equity"], trade["entry"], trade["risk"])
            allowed, reason = eng.can_enter(
                symbol, equity=state["equity"], positions={}, prices={},
                notional=notional, stop_distance=trade["risk"],
                expected_edge_bps=float(conf["measured_net_edge_bps"]), side=trade["side"])
            if not allowed:
                state["done"].append(key)
                skipped.append("guard")
                if log:
                    log(f"NITRO {symbol} refused: {reason}")
                continue
            eng.note_entry(symbol, risk_pct=eng.effective_risk_pct, notional=notional,
                           side=trade["side"])
            qty = notional / trade["entry"]
            state["open"][key] = {**trade, "symbol": symbol, "qty": qty,
                                  "notional": round(notional, 2),
                                  "opened_at": str(trade["entry_at"])}
            if log:
                log(f"NITRO OPEN {symbol} {trade['side']} {trade['tf']}m @ {trade['entry']:.2f} "
                    f"stop {trade['stop']:.2f} target {trade['target']:.2f}")

        # Close what the rules have resolved. "session end" from a partial plan
        # is not an exit -- only a real stop/target, or the actual cutoff.
        for key, pos in list(state["open"].items()):
            if pos["symbol"] != symbol:
                continue
            match = next((t for t in plan.trades if t["setup"] == key), None)
            if match is None:
                continue
            resolved = match["why"] in ("stop", "target") or now >= flat.to_pydatetime()
            if not resolved:
                continue
            exit_px = float(match["exit"])
            pnl = eng.net_pnl(pos["entry"], exit_px, pos["qty"])
            eng.record_exit(symbol, pnl)
            state["equity"] = round(float(state["equity"]) + float(pnl), 2)
            state["trades"] = int(state["trades"]) + 1
            if pnl > 0:
                state["wins"] = int(state["wins"]) + 1
            state["open"].pop(key)
            state["done"].append(key)
            _journal(day, {**pos, "exit": exit_px, "why": match["why"], "net": pnl})
            if log:
                log(f"NITRO CLOSE {symbol} {pos['side']} {match['why']} net ${pnl:+,.2f}")

    state["peak"] = max(float(state["peak"]), float(state["equity"]))
    dd = guard.drawdown_pct(float(state["peak"]), float(state["equity"]))
    if dd > guard.KILL_DRAWDOWN_PCT and not state.get("kill_switch_tripped"):
        state["kill_switch_tripped"] = True
        state["halted_reason"] = f"nitro lane drawdown {dd:.2f}%"

    state["last_line"] = _line(conf, state, eng.refusals_today(), skipped, seen_bias)
    if write:
        save(state)
    return state


def loop(cfg: dict | None, log=None, until: datetime | None = None,
         interval: float = 15.0, now_fn=_now_et) -> dict:
    """Poll until the session cutoff, then stop."""
    conf = _conf(cfg)
    state = load() or _fresh(conf)
    day = now_fn().date()
    flat = pd.Timestamp(datetime.combine(day, nitro._hm(conf["session"]["flat"])), tz=ET)
    until = until or (flat + pd.Timedelta(minutes=2)).to_pydatetime()
    if log:
        log(f"NITRO loop start, cutoff {flat:%H:%M} ET")

    last_commit = time.monotonic()
    while now_fn() < until:
        try:
            state = poll_once(cfg, state, log=log)
        except Exception as exc:            # one bad poll must not end the session
            if log:
                log(f"NITRO poll failed: {type(exc).__name__}: {exc}")
        if log:
            log.flush()
        if time.monotonic() - last_commit > 900:
            _write_line(state["last_line"])
            last_commit = time.monotonic()
        time.sleep(interval)
    save(state)
    _write_line(state["last_line"])
    if log:
        log(f"NITRO loop end: {state['last_line']}")
    return state


# --------------------------------------------------------------------------- #
# what Jason reads
# --------------------------------------------------------------------------- #

def _line(conf: dict, state: dict, refusals: list[str], skipped: list[str],
          bias: str) -> str:
    head = "NITRO-measure" if conf["mode"] == "measure" else "NITRO"
    net = _pct(state["equity"], state["initial_equity"])
    bits = [f"{head} {state['trades']} trades {net:+.2f}% (bias {bias})"]
    closed_today = [d for d in state.get("done", []) if str(d).startswith(("long", "short"))]
    if state["open"]:
        first = next(iter(state["open"].values()))
        bits.append(f"open {first['symbol']} {first['side']}")
    elif closed_today:
        bits.append(f"today {len(closed_today)} done")
    else:
        bits.append("today no trade")
    if refusals:
        bits.append(f"{len(refusals)} refused: {_short(refusals[0])}")
    elif skipped:
        top = max(set(skipped), key=skipped.count)
        bits.append(f"{len(skipped)} skips: {top}")
    return " | ".join(bits)


def _pct(a: float, b: float) -> float:
    return (float(a) / float(b) - 1.0) * 100.0 if b else 0.0


def _short(text: str, width: int = 46) -> str:
    return text if len(text) <= width else text[: width - 3].rstrip() + "..."


def _journal(day: date, trade: dict) -> None:
    p = Path(JOURNAL_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    rec = {"day": day.isoformat(), "symbol": trade["symbol"], "side": trade["side"],
           "tf": trade.get("tf"), "entry_at": str(trade.get("entry_at")),
           "entry": round(float(trade["entry"]), 4), "stop": round(float(trade["stop"]), 4),
           "target": round(float(trade["target"]), 4), "exit": round(float(trade["exit"]), 4),
           "why": trade["why"], "net_usd": round(float(trade["net"]), 2),
           "r": round(float(trade.get("r") or 0.0), 3)}
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")


def _skip_keys(path: Path | None = None) -> set[str]:
    """Setup keys already in the skip log, so a 15-second poll cannot repeat one."""
    p = Path(path or SKIPS_PATH)
    keys: set[str] = set()
    if not p.exists():
        return keys
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return keys
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        key = rec.get("key")
        if key:
            keys.add(str(key))
    return keys


def _skip_key(day: date, symbol: str, skip: dict) -> str:
    return "|".join([day.isoformat(), symbol, str(skip.get("tf")), str(skip.get("side")),
                     str(skip.get("c3_start")), str(skip.get("code"))])


def _log_skips(plan: nitro.Decision, symbol: str, conf: dict, seen: set[str],
               path: Path | None = None, now: datetime | None = None) -> int:
    """Append every declined setup that has levels to the skip log.

    Pure logging: it reads the plan, writes a file, and returns a count. The
    plan has already been decided; nothing here is fed back into a decision,
    and a failure to write must never disturb the lane, so it is best-effort.

    A skip without a setup identity ("no setup", "calendar", "no bias") is not
    logged: there is no setup to keep levels for, and it would be written on
    every poll for the whole session.
    """
    p = Path(path or SKIPS_PATH)
    written = 0
    records = []
    for s in plan.skips:
        if "c3_start" not in s:
            continue
        key = _skip_key(plan.day, symbol, s)
        if key in seen:
            continue
        records.append({
            "key": key, "logged_at": (now or _now_et()).isoformat(timespec="seconds"),
            "day": plan.day.isoformat(), "market": symbol,
            "futures": conf.get("symbols", {}).get(symbol),
            "timeframe": s.get("tf"), "setup_side": s.get("side"),
            "bias": s.get("bias"), "bias_level": s.get("bias_level"),
            "bias_at": s.get("bias_at"),
            "reason": s.get("code"), "why": s.get("why"),
            "c3_start": s.get("c3_start"), "c3_end": s.get("c3_end"),
            "level": s.get("level"), "tp": s.get("tp"),
            "triggered": s.get("triggered", False),
            "trigger_at": s.get("trigger_at"), "trigger_price": s.get("trigger_price"),
            "entry": s.get("entry"), "stop": s.get("stop"), "risk": s.get("risk"),
            "risk_pct": s.get("risk_pct"), "c1_at": s.get("c1_at"), "c2_at": s.get("c2_at"),
        })
    if not records:
        return 0
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec) + "\n")
        written = len(records)
    except OSError:                      # a full disk must not stop the session
        written = 0
    seen.update(_skip_key(plan.day, symbol, {
        "tf": r["timeframe"], "side": r["setup_side"], "c3_start": r["c3_start"],
        "code": r["reason"]}) for r in records)
    return written


def _bot_line(old: list[str]) -> str:
    """The bot's own line: every segment before the lane's first NITRO one.

    The lane's segment text itself contains " | ", so stripping only a trailing
    match left earlier copies in place and the line grew on every run. Keep the
    segments to the left of the first NITRO segment and drop the rest.
    """
    if old:
        kept: list[str] = []
        for seg in old[-1].split("|"):
            if seg.strip().upper().startswith("NITRO"):
                break
            kept.append(seg.strip())
        base = " | ".join(seg for seg in kept if seg)
        if base:
            return base
    return f"{_now_et():%Y-%m-%d} | paper"


def _write_line(text: str) -> None:
    if not text:
        return
    p = Path(SUMMARY_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    old = [ln for ln in p.read_text().strip().splitlines() if ln.strip()] if p.exists() else []
    tmp = p.with_suffix(".tmp")
    tmp.write_text(f"{_bot_line(old)} | {text}\n")
    tmp.replace(p)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Nitro CRT paper lane")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--config", default="config.json")
    args = ap.parse_args(argv)

    import bot
    log = bot.Logger(_now_et().strftime("%Y%m%dT%H%M%SZ") + "-nitro")
    try:
        cfg = bot.load_config(args.config, require_keys=False)
    except SystemExit as exc:
        log(str(exc))
        log.flush()
        return 2

    state = None
    if args.once or args.dry_run:
        state = poll_once(cfg, log=log, write=not args.dry_run)
        if not args.dry_run:
            _write_line(state["last_line"])
    else:
        state = loop(cfg, log=log)
        _write_line(state.get("last_line", ""))
    log(f"NITRO {state.get('last_line', '')}")
    log.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
