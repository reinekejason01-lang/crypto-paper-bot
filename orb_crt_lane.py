"""The ETF intraday lane: locked CRT on QQQ, SPY, DIA and GLD.

Paper only. This lane never sends an order and needs no broker key: it marks its
book to the real 5-minute prices after the US close, so the forward record is a
simulation on real data rather than a claim about fills. The Alpaca crypto book
in bot.py stays the only lane that talks to the broker.

Why a separate book: four equity positions and two crypto positions sharing one
account would fight over buying power and corrupt each other's P&L. The lane
keeps its own equity, its own state file and its own risk gate, and every other
guard (one entry per market per day, revenge block, size never rising after a
loss, daily/weekly caps, kill switch) still runs inside it.

It runs after every bot cycle and appends one segment to paper/summary.txt, so
the single line Jason reads on his phone still carries both lanes.

    python orb_crt_lane.py
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import execution
import guard
import orb_crt_rules as rules

ET = ZoneInfo("America/New_York")
STATE_PATH = Path("state/orb_crt.json")
JOURNAL_PATH = Path("paper/orb_crt_journal.jsonl")
EQUITY_PATH = Path("paper/orb_crt_equity.csv")
SUMMARY_PATH = Path("paper/summary.txt")

URL = ("https://query1.finance.yahoo.com/v8/finance/chart/{s}"
       "?interval={i}&range={r}&includePrePost=false")
UA = "Mozilla/5.0 (crypto-paper-bot; ETF lane, one request per symbol)"

DEFAULTS = {
    "enabled": True,
    "mode": "measure",              # "measure" labels the line and skips the edge gate
    "rule": "crt_bias_ema",
    "symbols": ["QQQ", "SPY", "DIA", "GLD"],
    "initial_equity": 10_000.0,
    "risk_per_trade_pct": 0.25,
    "max_position_pct": 5.0,
    "max_notional_usd": 500.0,
    "max_exposure_pct": 20.0,
    "min_minutes_after_close": 30,
    "measured_net_edge_bps": -2.8,
    "costs": {"fee_bps": 0.0, "slip_bps": 1.0, "spread_bps": 5.0},
}


def _now_et() -> datetime:
    return datetime.now(timezone.utc).astimezone(ET)


def _conf(cfg: dict | None) -> dict:
    raw = (cfg or {}).get("orb_crt") or {}
    conf = {**DEFAULTS, **{k: v for k, v in raw.items() if k != "costs"}}
    conf["costs"] = {**DEFAULTS["costs"], **(raw.get("costs") or {})}
    return conf


# --------------------------------------------------------------------------- #
# data (free, keyless; the same endpoint research/fetch_equity.py uses)
# --------------------------------------------------------------------------- #

def fetch_bars(symbol: str, interval: str = "5m", rng: str = "60d") -> pd.DataFrame:
    url = URL.format(s=symbol, i=interval, r=rng)
    last = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=45) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            res = payload["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            df = pd.DataFrame({"open": q["open"], "high": q["high"], "low": q["low"],
                               "close": q["close"], "volume": q["volume"]},
                              index=pd.to_datetime(res["timestamp"], unit="s", utc=True))
            return df.dropna()
        except Exception as exc:      # network, JSON shape, a symbol Yahoo renamed
            last = exc
            if attempt == 0:
                time.sleep(2.0)
    raise RuntimeError(f"{symbol} {interval} bars unavailable ({type(last).__name__}: {last})")


def session_on(bars: pd.DataFrame, day) -> pd.DataFrame | None:
    """That day's regular-session 5-minute bars, or None when the day is absent."""
    for d, frame in rules.sessions(bars):
        if d == day:
            return frame
    return None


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
        raise RuntimeError(f"{p} is unreadable ({type(exc).__name__}) -- refusing to "
                           "trade an unknown ETF book") from exc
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
            "peak": float(conf["initial_equity"]),
            "day": None, "day_start_equity": float(conf["initial_equity"]),
            "last_day": None, "started": None, "trades": 0, "wins": 0,
            "kill_switch_tripped": False, "halted_reason": None,
            "engine": {}, "last_note": ""}


# --------------------------------------------------------------------------- #
# the cycle
# --------------------------------------------------------------------------- #

def run(cfg: dict | None = None, log=None, now: datetime | None = None) -> dict | None:
    """One lane step. Returns the summary segment, or None when nothing to say."""
    conf = _conf(cfg)
    if not conf["enabled"]:
        return None
    now = now or _now_et()
    aware = now if now.tzinfo else now.replace(tzinfo=ET)
    today = aware.astimezone(ET)
    day = today.date()

    if day.weekday() >= 5:
        return None
    if today.hour * 60 + today.minute < 16 * 60 + int(conf["min_minutes_after_close"]):
        return None                      # the session is still running

    state = load() or _fresh(conf)
    for key, value in _fresh(conf).items():
        state.setdefault(key, value)
    if state.get("started") is None:
        state["started"] = day.isoformat()
    if state.get("last_day") == day.isoformat():
        return state.get("last_note") or None      # already recorded today

    if state.get("day") != day.isoformat():
        state["day"] = day.isoformat()
        state["day_start_equity"] = float(state["equity"])

    setup = rules.SETUPS.get(conf["rule"])
    if setup is None:
        raise RuntimeError(f"unknown locked rule {conf['rule']!r}")

    eng = _engine(cfg, state, conf, day, log)
    found: list[dict] = []
    errors: list[str] = []
    seen_session = 0
    for symbol in conf["symbols"]:
        try:
            bars5 = fetch_bars(symbol, "5m", "60d")
            h1 = fetch_bars(symbol, "1h", "730d")
        except Exception as exc:
            errors.append(f"{symbol} data")
            if log is not None:
                log(f"ORB_CRT {symbol}: {exc}")
            continue
        day_bars = session_on(bars5, day)
        if day_bars is None:
            continue
        seen_session += 1
        trade = rules.find_trade(day_bars, h1, setup)
        if trade is None:
            continue
        trade["symbol"] = symbol
        found.append(trade)

    if errors and not seen_session:
        # Nothing could be read: say so, do not mark the day done, and let the
        # next cycle (or the next day) try again.
        state["last_note"] = f"{_head(conf)} no data ({', '.join(errors[:2])})"
        save(state)
        if log is not None:
            log(f"ORB_CRT: no ETF data -- {', '.join(errors)}")
        return state["last_note"]

    booked: list[dict] = []
    for trade in found:
        notional, risk_usd = eng.size_position(state["equity"], trade["entry"], trade["risk"])
        ok, why = eng.can_enter(
            trade["symbol"], equity=state["equity"], positions={}, prices={},
            notional=notional, stop_distance=trade["risk"],
            expected_edge_bps=float(conf["measured_net_edge_bps"]), side=trade["side"])
        if not ok:
            continue
        eng.note_entry(trade["symbol"], risk_pct=eng.effective_risk_pct, notional=notional,
                       side=trade["side"])
        qty = notional / trade["entry"]
        net = eng.net_pnl(trade["entry"], trade["exit"], qty)
        eng.record_exit(trade["symbol"], net)
        state["equity"] = round(float(state["equity"]) + float(net), 2)
        state["trades"] = int(state["trades"]) + 1
        if net > 0:
            state["wins"] = int(state["wins"]) + 1
        booked.append({**trade, "net": round(float(net), 2), "qty": round(qty, 4),
                       "notional": round(notional, 2)})
        if log is not None:
            log(f"ORB_CRT {trade['symbol']} {trade['side']} {trade['entry_at']:%H:%M}->"
                f"{trade['exit_at']:%H:%M} {trade['reason']} net=${net:+,.2f}")

    state["peak"] = max(float(state["peak"]), float(state["equity"]))
    drawdown = guard.drawdown_pct(float(state["peak"]), float(state["equity"]))
    if drawdown > guard.KILL_DRAWDOWN_PCT and not state.get("kill_switch_tripped"):
        state["kill_switch_tripped"] = True
        state["halted_reason"] = (f"ETF lane drawdown {drawdown:.2f}% is above "
                                  f"{guard.KILL_DRAWDOWN_PCT:.0f}%")

    refusals = eng.refusals_today()
    segment = _segment(conf, state, booked, refusals, seen_session)
    state["last_day"] = day.isoformat()
    state["last_note"] = segment
    save(state)

    _write_journal(day, booked, conf)
    _write_equity(day, state, booked)
    return segment


def _engine(cfg: dict | None, state: dict, conf: dict, day, log=None) -> execution.Engine:
    base = dict((cfg or {}).get("engine") or {})
    base.update({
        # A stock account can short; the crypto spot book cannot. This is venue
        # capability, not a relaxed risk guard.
        "allow_short": True,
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
    return execution.Engine(lane_cfg, state, equity=float(state["equity"]),
                            log=log, day=day)


# --------------------------------------------------------------------------- #
# what Jason reads
# --------------------------------------------------------------------------- #

def _head(conf: dict) -> str:
    return "CRT-measure" if conf["mode"] == "measure" else "CRT"


def _pct(a: float, b: float) -> float:
    return (float(a) / float(b) - 1.0) * 100.0 if b else 0.0


def _segment(conf: dict, state: dict, booked: list[dict], refusals: list[str],
             seen_session: int) -> str:
    """The one segment appended to paper/summary.txt. Phone-width, no jargon."""
    ret = _pct(state["equity"], state["initial_equity"])
    since = str(state.get("started") or "")[5:]
    bits = [f"{_head(conf)} {'/'.join(conf['symbols'])} {ret:+.2f}% "
            f"({state['trades']} trades since {since})"]
    if booked:
        t = booked[0]
        result = f"{t['r']:+.2f}R ${t['net']:+,.2f}"
        bits.append(f"today {t['symbol']} {t['side']} {result}")
        if len(booked) > 1:
            bits[-1] += f" +{len(booked) - 1} more"
    elif seen_session == 0:
        bits.append("today closed")
    else:
        bits.append("today no signal")
    if refusals:
        bits.append(f"{len(refusals)} refused: {_short(refusals[0])}")
    return " | ".join(bits)


def _short(reason: str, width: int = 48) -> str:
    return reason if len(reason) <= width else reason[: width - 3].rstrip() + "..."


def append_summary(text: str, path: Path | None = None) -> bool:
    """Add the lane's segment to the bot's line, replacing an earlier one."""
    if not text:
        return False
    p = Path(path or SUMMARY_PATH)
    if not p.exists():
        return False
    lines = p.read_text().strip().splitlines()
    if not lines:
        return False
    bot_line = re.sub(r"\s*\|\s*CRT[^|]*$", "", lines[-1]).rstrip()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(bot_line + " | " + text + "\n")
    tmp.replace(p)
    return True


def _write_journal(day, booked: list[dict], conf: dict) -> None:
    if not booked:
        return
    p = Path(JOURNAL_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for t in booked:
        rows.append(json.dumps({
            "day": day.isoformat(), "symbol": t["symbol"], "side": t["side"],
            "rule": conf["rule"], "bias": conf["mode"],
            "at": f"{t['entry_at']:%H:%M}", "exit_at": f"{t['exit_at']:%H:%M}",
            "entry": round(t["entry"], 4), "stop": round(t["stop"], 4),
            "target": round(t["target"], 4), "exit": round(t["exit"], 4),
            "why": t["reason"], "r": round(t["r"], 3),
            "net_usd": t["net"], "cost_bps": round(2 * (conf["costs"]["slip_bps"]
                                                       + conf["costs"]["spread_bps"] / 2), 2),
        }))
    with open(p, "a", encoding="utf-8") as fh:
        fh.write("\n".join(rows) + "\n")


def _write_equity(day, state: dict, booked: list[dict]) -> None:
    p = Path(EQUITY_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    header = "day,equity,peak,trades,net_usd"
    body = []
    if p.exists():
        lines = p.read_text().strip().splitlines()
        body = lines[1:] if lines else []
    row = ",".join([day.isoformat(), f"{state['equity']:.2f}", f"{state['peak']:.2f}",
                    str(state["trades"]),
                    f"{sum(t['net'] for t in booked):.2f}"])
    if body and body[-1].split(",")[0] == day.isoformat():
        body[-1] = row
    else:
        body.append(row)
    p.write_text(header + "\n" + "\n".join(body) + "\n")


def main(argv: list[str] | None = None) -> int:
    import bot
    log = bot.Logger(_now_et().strftime("%Y%m%dT%H%M%SZ") + "-etf")
    try:
        cfg = bot.load_config("config.json", require_keys=False)
    except SystemExit as exc:
        log(str(exc))
        log.flush()
        return 2
    segment = None
    try:
        segment = run(cfg, log)
    except Exception as exc:
        log(f"ORB_CRT lane FAILED: {type(exc).__name__}: {exc}")
        segment = f"CRT data error ({type(exc).__name__})"
    if segment:
        append_summary(segment)
        log(f"ORB_CRT {segment}")
    log.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
