"""The Nitro CRT lane on US100, as two short-lived session jobs.

Why two jobs and not one loop
-----------------------------
GitHub caps a job at 240 minutes. The New York window is 09:30-13:00 ET (210
minutes) and the Asian window is 19:00-22:00 ET (180 minutes), so each window
fits inside one job on its own. The lane therefore runs **one job per window**,
each with its own cron and its own `concurrency` group, instead of one process
spanning the sixteen hours between them. Nothing is lost between them: the state
file is committed at the end of each job, and each window keeps its own book,
its own trade cap and its own done-list.

Both windows use the same rules as the Alpaca lane, unchanged: the 1h bias, the
15m/30m/1h CRT, the 1.5R target with the stop derived from it, the chop gate,
the 0.25% stop floor, one entry per market per session, the daily and weekly loss
limits and the 12% drawdown kill switch.

What it trades on
-----------------
* ``mode: "paper"`` keeps its own book. Prices come from cTrader when the demo
  API answers, otherwise from the Nasdaq-100 future (``NQ=F``) as a stated proxy,
  which is what lets the three days before KYC finish counting. The daily line
  says which of the two it used.
* ``mode: "demo"`` sends the order to the demo account through
  ``ctrader_transport``, which refuses any host but ``demo.ctraderapi.com`` and
  any account but 5385798.

    python ctrader_lane.py --session ny        # one loop for the NY window
    python ctrader_lane.py --session asian     # one loop for the Asian window
    python ctrader_lane.py --session both --once   # a single evaluation each
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import ctrader_orders as orders
import execution
import guard
import nitro_crt as nitro

ET = ZoneInfo("America/New_York")

STATE_PATH = Path("state/ctrader_lane.json")
JOURNAL_PATH = Path("paper/ctrader_journal.jsonl")
SKIPS_PATH = Path("paper/ctrader_skips.jsonl")
SPREAD_PATH = Path("paper/ctrader_spread.jsonl")
SUMMARY_PATH = Path("paper/ctrader_summary.txt")
CALENDAR_PATH = Path("calendar_us.json")

#: The two windows, exactly as the research document describes them. Both are
#: overridable in config; these are the starting points, not hidden constants.
SESSIONS = {
    "ny": {"enabled": True, "start": "09:30", "entry_cutoff": "12:00", "flat": "13:00",
           "max_trades_per_day": 2},
    "asian": {"enabled": True, "start": "19:00", "entry_cutoff": "22:00", "flat": "22:00",
              "max_trades_per_day": 2},
}

DEFAULTS = {
    "enabled": True,
    "mode": "paper",                     # paper | demo (demo is demo-only by construction)
    "symbol": "US100",
    "symbol_names": ["US100", "NAS100", "USTEC", "US100.cash", "NAS100.cash"],
    "initial_equity": 50_000.0,
    "risk_per_trade_pct": 1.0,
    "max_position_pct": 400.0,           # 1:200 leverage; the risk cap is the real control
    "max_notional_usd": 200_000.0,
    "max_exposure_pct": 400.0,
    "measured_net_edge_bps": 0.4,        # the measured US100 spread, see research/ctrader_cost.py
    "max_spread_bps": 3.0,               # a wider quote than this is not a trade
    "no_bias_policy": "SKIP",
    "entry_style": "DIRECT",
    "target_r": 1.5,
    "min_stop_pct": 0.25,
    "rejection_body": 0.55,
    "setup_timeframes": [15, 30, 60],
    "pivot_k": 2,
    "chop": {"bars": 20, "flip_bars": 30, "wick_ratio": 0.65, "body_ratio": 0.35},
    "costs": {"fee_bps": 0.0, "slip_bps": 0.0, "spread_bps": 0.4},
    "sessions": SESSIONS,
    # -- conformance to the strategy document, section 11 and 12. Off here so a
    # lane that has not asked still behaves exactly as before; the shipped
    # nitro_ctrader block turns them on. --
    "log_pattern_rejects": False,      # H4: log B4/B5 rejections
    "rejected_zone_rule": False,       # G3: no trade into a level that rejected twice
    "second_entry_requires_aplus": False,   # E2
    "no_bias_risk_multiplier": 1.0,    # A13: reduced grade when bias is NONE
    "max_drawdown_r": 0.0,             # H1: 0 disables, the document says 15R
    "slippage_window": 50,             # H3
    "slippage_tol_bps": 2.0,           # H3
    "require_monday_catalyst": False,  # F5
    "flag_newless_week": False,        # F8
    "confluence_tol_bps": 10.0,        # G4
    "zone_min_rejections": 2,         # G3
}


# --------------------------------------------------------------------------- #
# config
# --------------------------------------------------------------------------- #

def _conf(cfg: dict | None) -> dict:
    raw = (cfg or {}).get("nitro_ctrader") or {}
    conf = {**DEFAULTS, **{k: v for k, v in raw.items() if k not in ("costs", "sessions", "chop")}}
    conf["costs"] = {**DEFAULTS["costs"], **(raw.get("costs") or {})}
    conf["chop"] = {**DEFAULTS["chop"], **(raw.get("chop") or {})}
    sessions = {}
    for name, base in SESSIONS.items():
        given = (raw.get("sessions") or {}).get(name) or {}
        sessions[name] = {**base, **given}
    conf["sessions"] = sessions
    return conf


def selected_sessions(conf: dict, mode: str | None = None,
                      looping: bool = False) -> list[str]:
    """Which windows this process runs: neither, one, or both.

    ``looping=True`` refuses both, because one process cannot hold from the 09:30
    open to the 22:00 flat -- that is 12.5 hours against GitHub's 240-minute job
    cap. Two windows mean two jobs; a single evaluation of both is fine.
    """
    choice = (mode or conf.get("sessions_mode") or "both").strip().lower()
    if choice in ("none", "off", "no"):
        return []
    if choice in ("both", "all"):
        names = [n for n in SESSIONS if conf["sessions"][n].get("enabled", True)]
        if looping and len(names) > 1:
            raise ValueError(
                "both windows in one loop would run 12.5 hours past the 240-minute job "
                "limit -- run one job per window, or --once for a single evaluation")
        return names
    if choice not in SESSIONS:
        raise ValueError(f"unknown session {choice!r}; use none, ny, asian or both")
    return [choice] if conf["sessions"][choice].get("enabled", True) else []


def rules_conf(conf: dict, session: str) -> dict:
    """The rule configuration for one window, with its own cap and its own hours."""
    block = conf["sessions"][session]
    return {
        **nitro.DEFAULTS,
        "setup_timeframes": conf["setup_timeframes"],
        "pivot_k": conf["pivot_k"],
        "rejection_body": conf["rejection_body"],
        "no_bias_policy": conf["no_bias_policy"],
        "entry_style": conf["entry_style"],
        "target_r": conf["target_r"],
        "min_stop_pct": conf["min_stop_pct"],
        "max_trades_per_day": int(block["max_trades_per_day"]),
        "chop": conf["chop"],
        "log_pattern_rejects": bool(conf.get("log_pattern_rejects")),
        "confluence_tol_bps": float(conf.get("confluence_tol_bps") or 10.0),
        "zone_min_rejections": int(conf.get("zone_min_rejections") or 2),
        "session": {"start": block["start"], "entry_cutoff": block["entry_cutoff"],
                    "flat": block["flat"]},
    }


def session_times(conf: dict, session: str, day: date) -> tuple[datetime, datetime, datetime]:
    """(start, entry cutoff, flat) for one window on one ET day."""
    block = conf["sessions"][session]
    start, flat = nitro.session_window(day, {"session": block})
    cutoff = pd.Timestamp(datetime.combine(day, nitro._hm(block["entry_cutoff"])), tz=ET)
    return start.to_pydatetime(), cutoff.to_pydatetime(), flat.to_pydatetime()


# --------------------------------------------------------------------------- #
# timing and the calendar
# --------------------------------------------------------------------------- #

def session_gate(session: str, day: date, cal: dict | None = None) -> dict:
    """Whether this window may trade on this ET day, and why not.

    The New York window uses the lane's own calendar unchanged. The Asian window
    cannot: it opens at 18:00 ET on Sunday, when the futures week starts, and is
    closed on Friday evening, so the NYSE weekday rule is the wrong rule for it.
    That is a timing gate, not a change to any setup rule.
    """
    cal = cal or {}
    if session == "ny":
        return nitro.calendar_gate(day, cal)
    holidays = {**nitro.market_holidays(day.year), **(cal.get("holidays") or {})}
    label = holidays.get(day) or holidays.get(day.isoformat())
    if label:
        return {"skip": True, "why": f"{label}", "unknown": []}
    if day.weekday() == 4:                       # Friday: CME closes 17:00 ET
        return {"skip": True, "why": "Friday evening: futures market closed", "unknown": []}
    return {"skip": False, "why": "",
            "unknown": ["Sunday open" if day.weekday() == 6 else "overnight session"]}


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
    equity = float(conf["initial_equity"])
    return {"version": 1, "equity": equity, "initial_equity": equity, "peak": equity,
            "day": None, "day_start_equity": equity, "sessions": {},
            "kill_switch_tripped": False, "halted_reason": None, "last_line": ""}


def session_state(state: dict, session: str, day: date) -> dict:
    """The per-window book: its own done-list, open trades and entry cap."""
    rec = state["sessions"].setdefault(session, {
        "open": {}, "done": [], "engine": {}, "trades": 0, "wins": 0, "day": None,
        "line": "", "deal_pnl": 0.0})
    if rec.get("day") != day.isoformat():
        rec["day"] = day.isoformat()
        rec["open"] = {}
        rec["done"] = []
        rec["trades"] = 0
        rec["wins"] = 0
        rec["deal_pnl"] = 0.0
        rec["started"] = None
    return rec


# --------------------------------------------------------------------------- #
# data sources
# --------------------------------------------------------------------------- #

def _now_et() -> datetime:
    return datetime.now(timezone.utc).astimezone(ET)


def frame_from_bars(bars: list[dict] | pd.DataFrame, minutes: int, now: datetime) -> pd.DataFrame:
    """Closed bars only, indexed in ET, with the forming bar dropped.

    ``nitro.closed_only`` infers the bar length from the index, which is wrong
    for an hourly series with overnight gaps; the length is known here.
    """
    if isinstance(bars, pd.DataFrame):
        df = bars.copy()
    else:
        df = pd.DataFrame(bars)
        if df.empty:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        df = df.set_index("at")
    if df.empty:
        return df
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    df.index = df.index.tz_convert(ET)
    df = df.sort_index()
    now = now if now.tzinfo else now.replace(tzinfo=ET)
    df = df.loc[df.index + pd.Timedelta(minutes=minutes) <= now.astimezone(ET)]
    return df[["open", "high", "low", "close", "volume"]]


class YahooFeed:
    """Nasdaq-100 futures as a stated proxy, so the paper book can start today.

    Used only when the cTrader demo API has not answered: the application is in
    Spotware's review queue, and without it there are no cTrader quotes at all.
    The label on every line says which feed produced the numbers.
    """

    label = "NQ=F proxy"

    def __init__(self, symbol: str = "NQ=F", log=None):
        self.symbol = symbol
        self.log = log

    def frames(self, now: datetime) -> tuple[pd.DataFrame, pd.DataFrame]:
        import nitro_crt_lane as etf_lane       # reuse the keyless Yahoo fetch
        m1 = frame_from_bars(etf_lane.fetch_bars(self.symbol, "1m", "2d"), 1, now)
        h1 = frame_from_bars(etf_lane.fetch_bars(self.symbol, "1h", "730d"), 60, now)
        return m1, h1

    def quote(self) -> dict | None:
        return None

    def settle(self) -> float | None:
        return None


class CtraderFeed:
    """The demo Open API: real US100 bars and quotes, and demo orders if asked."""

    label = "cTrader US100"

    def __init__(self, transport, symbol: dict, log=None):
        self.transport = transport
        self.symbol = symbol
        self.log = log
        self.symbol_id = int(symbol["symbolId"])
        self.last_quote: dict | None = None
        transport.subscribe_spots(self.symbol_id)

    def frames(self, now: datetime) -> tuple[pd.DataFrame, pd.DataFrame]:
        m1 = frame_from_bars(self.transport.trendbars(self.symbol_id, 1, count=300),
                             1, now)
        h1 = frame_from_bars(self.transport.trendbars(self.symbol_id, 9, count=300),
                             60, now)
        return m1, h1

    def quote(self) -> dict | None:
        for event in self.transport.drain():
            quote = self.transport.quote_from_event(event)
            if quote:
                self.last_quote = quote
        return self.last_quote

    def settle(self) -> float | None:
        try:
            return self.transport.balance()
        except Exception:                       # a balance read must not end a session
            return None


def build_feed(conf: dict, source: str, log=None, env: dict | None = None):
    """Choose the price source, and say which one was chosen.

    ``source="auto"`` prefers cTrader and falls back to the futures proxy with a
    logged reason. It never falls back silently, and the label it returns is what
    every line prints.
    """
    import ctrader_transport as transport_mod

    if source in ("auto", "ctrader"):
        try:
            tx = transport_mod.from_env(env=env, log=log).login()
            symbol = tx.find_symbol(conf["symbol_names"])
            tx.trader_info()
            if log:
                # The broker's own numbers, not Pepperstone's marketing page: the
                # value of a point per lot is derived from the lot size it reports
                # (lotSize is in 1/100 of a unit, one unit being one index point).
                lot = int(symbol.get("lotSize") or 0)
                log(f"CTRADER {symbol.get('symbolName')} id={symbol.get('symbolId')} "
                    f"digits={symbol.get('digits')} min={symbol.get('minVolume')} "
                    f"step={symbol.get('stepVolume')} lot={lot} "
                    f"(${lot / 100:.2f} per point per lot) (demo {tx.account_id})")
            return CtraderFeed(tx, symbol, log=log), symbol
        except Exception as exc:
            if source == "ctrader":
                raise
            if log:
                log(f"CTRADER unavailable ({type(exc).__name__}: {exc}) -- "
                    "paper book on the NQ=F proxy instead")
    if log:
        log("CTRADER paper book on the NQ=F proxy (no orders possible on this feed)")
    return YahooFeed(log=log), None


# --------------------------------------------------------------------------- #
# one pass
# --------------------------------------------------------------------------- #

def _engine(cfg: dict | None, state: dict, rec: dict, conf: dict, day: date) -> execution.Engine:
    base = dict((cfg or {}).get("engine") or {})
    base.update({
        "allow_short": True,
        "measurement_mode": conf["mode"] == "paper",
        "max_notional_usd": float(conf["max_notional_usd"]),
        "max_exposure_pct": float(conf["max_exposure_pct"]),
        "max_open_positions": 1,
        "risk_per_trade_pct": float(conf["risk_per_trade_pct"]),
        "max_position_pct": float(conf["max_position_pct"]),
        "costs": dict(conf["costs"]),
        "strategies": {"orb": False, "crt": False},
    })
    lane_cfg = {"engine": base, "risk_per_trade_pct": float(conf["risk_per_trade_pct"]),
                "max_position_pct": float(conf["max_position_pct"]),
                "max_open_positions": 1}
    # The engine's ledger lives inside the window's own book, so NY's two trades
    # and the Asian window's two trades are separate caps on one account.
    view = {"engine": rec.setdefault("engine", {}),
            "kill_switch_tripped": state.get("kill_switch_tripped"),
            "day_start_equity": state.get("day_start_equity"),
            "peak_equity": state.get("peak")}
    return execution.Engine(lane_cfg, view, equity=float(state["equity"]), log=None, day=day)


def poll_once(cfg: dict | None, session: str, now: datetime | None = None,
              state: dict | None = None, feed=None, symbol: dict | None = None,
              log=None, write: bool = True) -> dict:
    """One pass for one window: gate, plan, size, book, close."""
    conf = _conf(cfg)
    now = (now or _now_et()).astimezone(ET)
    state = state if state is not None else (load() or _fresh(conf))
    for key, value in _fresh(conf).items():
        state.setdefault(key, value)
    day = now.date()
    if state.get("day") != day.isoformat():
        state["day"] = day.isoformat()
        state["day_start_equity"] = float(state["equity"])

    rec = session_state(state, session, day)
    start, cutoff, flat = session_times(conf, session, day)

    gate = session_gate(session, day, _calendar_for(session, conf))
    if gate["skip"]:
        return _stand_down(conf, state, rec, session, gate["why"], log, write)

    if now < start:
        rec["line"] = f"CTRADER waiting for the {session} window at {start:%H:%M} ET"
        state["last_line"] = rec["line"]
        if write:
            save(state)
        return state
    if now >= flat:
        # E5: the bell closes the book, not the next day's reset. Anything still
        # open is flattened at the last closed price (or the broker's own fill in
        # demo mode) and journalled as a session-end exit, so a position can
        # never be silently forgotten between windows.
        _flatten_open(conf, state, rec, session, feed, now, log)
        return _stand_down(conf, state, rec, session, "session over", log, write)
    late = (now - start).total_seconds()
    if late > 300 and not rec.get("started"):
        return _stand_down(conf, state, rec, session,
                           f"late start ({int(late // 60)}m after the open)", log, write)
    if not rec.get("started"):
        rec["started"] = now.isoformat(timespec="seconds")

    if feed is None:
        feed, symbol = build_feed(conf, "auto", log=log)

    quote = _with_spread(feed.quote() if hasattr(feed, "quote") else None)
    _log_spread(day, session, quote, conf, rec, now)
    if quote and quote.get("spread_bps", 0) > float(conf["max_spread_bps"]):
        return _stand_down(conf, state, rec, session,
                           f"spread {quote['spread_bps']:.2f} bps above the "
                           f"{conf['max_spread_bps']:.2f} bps limit", log, write)

    try:
        m1, h1 = feed.frames(now)
    except Exception as exc:
        rec["line"] = f"CTRADER {session} data failed: {type(exc).__name__}: {exc}"
        if log:
            log(rec["line"])
        if write:
            save(state)
        return state

    rules = rules_conf(conf, session)
    session_bars = m1.loc[m1.index >= pd.Timestamp(start)]
    if session_bars.empty:
        return _stand_down(conf, state, rec, session, "no bars in the window yet", log, write)

    plan = nitro.plan_session(session_bars, h1, day, rules,
                              calendar=_calendar_for(session, conf))
    eng = _engine(cfg, state, rec, conf, day)
    skipped = [s["code"] for s in plan.skips]
    _log_skips(plan, session, conf, now)

    for trade in plan.trades:
        key = trade["setup"]
        if key in rec["done"] or key in rec["open"]:
            continue
        if trade["entry_at"].to_pydatetime() > now:
            continue                     # the fill bar has not closed yet
        grade = _grade(trade, h1, rules, conf, plan.levels.get(trade["setup"]))
        if grade.get("blocked"):
            skipped.append("into rejected zone")
            rec["done"].append(key)
            if log:
                log(f"CTRADER {session} refused {trade['side']} {key}: {grade['why']}")
            continue
        # The engine already refuses a second entry per market per session, so
        # this guard cannot fire today; it is what makes E2 true on the day the
        # cap is raised, rather than a comment promising it.
        taken_today = int(rec["trades"]) + len(rec["open"])
        if (bool(conf.get("second_entry_requires_aplus")) and taken_today >= 1
                and grade["grade"] != "A+"):
            skipped.append("second entry needs A+")
            rec["done"].append(key)
            if log:
                log(f"CTRADER {session} refused {key}: a second entry needs A+ confluence "
                    f"(this one is {grade['grade']})")
            continue
        risk_pct = float(eng.effective_risk_pct)
        if grade["grade"] == "B" and conf["no_bias_policy"] == "FIRST_ANY_DIRECTION":
            # A13: a setup taken with no bias behind it is a reduced-grade trade,
            # so it is sized down rather than treated as equal to an A+ one.
            risk_pct *= float(conf.get("no_bias_risk_multiplier") or 1.0)
        risk_usd = float(state["equity"]) * risk_pct / 100.0
        size = orders.size_volume(risk_usd, trade["entry"], trade["stop"],
                                  symbol or _paper_symbol(conf))
        if not size["ok"]:
            skipped.append("size")
            rec["done"].append(key)
            if log:
                log(f"CTRADER {session} refused {trade['side']}: {size['why']}")
            continue
        notional = size["units"] * trade["entry"]
        if notional > float(conf["max_notional_usd"]):
            skipped.append("notional cap")
            rec["done"].append(key)
            if log:
                log(f"CTRADER {session} refused: ${notional:,.0f} notional is above the "
                    f"${conf['max_notional_usd']:,.0f} cap")
            continue
        allowed, reason = eng.can_enter(
            conf["symbol"], equity=float(state["equity"]), positions={}, prices={},
            notional=notional, stop_distance=trade["risk"],
            expected_edge_bps=float(conf["measured_net_edge_bps"]), side=trade["side"])
        if not allowed:
            skipped.append("guard")
            rec["done"].append(key)
            if log:
                log(f"CTRADER {session} refused: {reason}")
            continue
        eng.note_entry(conf["symbol"], risk_pct=risk_pct,
                       notional=notional, side=trade["side"])
        placed = None
        if conf["mode"] == "demo" and symbol is not None and hasattr(feed, "transport"):
            try:
                placed = feed.transport.place_protected(
                    side=trade["side"], volume=size["volume"], entry=trade["entry"],
                    stop=trade["stop"], target=trade["target"], symbol=symbol,
                    comment=f"nitro-{session}")
            except Exception as exc:
                rec["done"].append(key)
                if log:
                    log(f"CTRADER {session} order refused by the demo: "
                        f"{type(exc).__name__}: {exc}")
                continue
        rec["open"][key] = {**trade, "session": session, "units": size["units"],
                            "volume": size["volume"],
                            "notional": round(notional, 2),
                            "risk_usd": round(size["units"] * trade["risk"], 2),
                            "grade": grade["grade"], "grade_why": grade["why"],
                            "level": plan.levels.get(key, trade["entry"]),
                            "position_id": (placed or {}).get("position_id"),
                            "fill": (placed or {}).get("price") or trade["entry"]}
        if log:
            # G4: the non-confluent version is identifiable from the line alone.
            log(f"CTRADER {conf['mode'].upper()} OPEN {session} {trade['side']} "
                f"{trade['tf']}m @ {trade['entry']:.2f} stop {trade['stop']:.2f} "
                f"target {trade['target']:.2f} {size['units']:.2f} units "
                f"(${risk_usd:,.0f} risk) grade {grade['grade']}"
                + (f" ({grade['why']})" if grade["why"] else ""))

    for key, pos in list(rec["open"].items()):
        match = next((t for t in plan.trades if t["setup"] == key), None)
        if match is None:
            continue
        resolved = match["why"] in ("stop", "target") or now >= flat
        if not resolved:
            continue
        exit_px = float(match["exit"])
        pnl = eng.net_pnl(pos["entry"], exit_px, pos["units"])
        broker_closed = None
        if conf["mode"] == "demo" and hasattr(feed, "transport") and pos.get("position_id"):
            broker_closed = _close_on_demo(feed.transport, pos, log=log)
            _track_slippage(state, pos, conf)
            if broker_closed is not None:
                _check_size_against_broker(pos, broker_closed, exit_px, state, log)
                pnl = broker_closed
        state["equity"] = round(float(state["equity"]) + float(pnl), 2)
        rec["trades"] += 1
        if pnl > 0:
            rec["wins"] += 1
        rec["deal_pnl"] = round(float(rec.get("deal_pnl") or 0.0) + float(pnl), 2)
        rec["open"].pop(key)
        rec["done"].append(key)
        eng.record_exit(conf["symbol"], pnl)
        _journal(day, {**pos, "exit": exit_px, "why": match["why"], "net": pnl})
        if log:
            log(f"CTRADER {conf['mode'].upper()} CLOSE {session} {pos['side']} "
                f"{match['why']} net ${pnl:+,.2f}")

    if conf["mode"] == "demo" and hasattr(feed, "settle"):
        live = feed.settle()
        if live is not None:
            state["equity"] = round(float(live), 2)

    state["peak"] = max(float(state["peak"]), float(state["equity"]))
    dd = guard.drawdown_pct(float(state["peak"]), float(state["equity"]))
    if dd > guard.KILL_DRAWDOWN_PCT and not state.get("kill_switch_tripped"):
        state["kill_switch_tripped"] = True
        state["halted_reason"] = f"ctrader lane drawdown {dd:.2f}%"

    # H1: the document's stop-and-diagnose limit is expressed in R, not percent.
    # R here is one trade's risk at the current setting, so 15R means "fifteen
    # losses in a row" and is comparable across a risk change.
    risk_ref = float(state.get("risk_ref_usd") or 0.0)
    if risk_ref <= 0:
        risk_ref = float(state["initial_equity"]) * float(conf["risk_per_trade_pct"]) / 100.0
        state["risk_ref_usd"] = round(risk_ref, 2)
    dd_usd = max(0.0, float(state["peak"]) - float(state["equity"]))
    state["drawdown_r"] = round(dd_usd / risk_ref, 3) if risk_ref > 0 else 0.0
    limit_r = float(conf.get("max_drawdown_r") or 0.0)
    if limit_r > 0 and state["drawdown_r"] > limit_r and not state.get("kill_switch_tripped"):
        state["kill_switch_tripped"] = True
        state["halted_reason"] = (
            f"drawdown {state['drawdown_r']:.1f}R is past the {limit_r:.0f}R "
            "stop-and-diagnose limit")
        if log:
            log("CTRADER " + state["halted_reason"])

    _check_slippage_drift(state, conf, log)
    _flag_newless_week(session, day, rec, conf, log)

    rec["line"] = _line(conf, state, rec, plan.bias.get("state", "NONE"), skipped, feed)
    state["last_line"] = rec["line"]
    if write:
        save(state)
    return state


def _with_spread(quote: dict | None) -> dict | None:
    """Add the spread in bps to a quote, so the gate and the log agree."""
    if not quote or not quote.get("bid") or not quote.get("ask"):
        return None
    bid, ask = float(quote["bid"]), float(quote["ask"])
    return {**quote, "spread_bps": round((ask - bid) / bid * 10_000.0, 4)}


def _paper_symbol(conf: dict) -> dict:
    """Fallback symbol metadata for the paper book, which places no orders.

    The paper book only needs the volume step, and it is never sent anywhere; the
    demo path always uses the broker's own numbers. Kept explicit so the paper
    path cannot borrow a hardcoded contract size by accident.
    """
    return {"stepVolume": 1, "minVolume": 1, "digits": 2, "symbolId": 0,
            "symbolName": conf["symbol"]}


def _close_on_demo(transport, pos: dict, log=None) -> float | None:
    """Close a demo position and return the broker's realised net, if it gives one."""
    try:
        out = transport.close_position(int(pos["position_id"]), int(pos["volume"]))
    except Exception as exc:
        if log:
            log(f"CTRADER demo close failed ({type(exc).__name__}: {exc}); "
                "reconciling instead")
        return None
    detail = ((out.get("deal") or {}).get("closePositionDetail") or {})
    if not detail:
        return None
    digits = int(detail.get("moneyDigits") or 0)
    scale = 10 ** digits
    gross = float(detail.get("grossProfit") or 0) / scale
    swap = float(detail.get("swap") or 0) / scale
    commission = float(detail.get("commission") or 0) / scale
    return round(gross - swap - commission, 2)


def _check_size_against_broker(pos: dict, broker_pnl: float, exit_px: float,
                               state: dict, log=None) -> None:
    """The broker's money is the truth about size; a mismatch trips the kill switch.

    If the realised P&L is far from what the stop distance and the volume imply,
    the volume-to-risk assumption is wrong, and every later trade would be sized
    wrongly too. That is not something to log and carry on from.
    """
    expected = pos["units"] * (float(exit_px) - float(pos["entry"])) * (
        1 if pos["side"] == "long" else -1)
    if abs(expected) < 1e-9:
        return
    if abs(broker_pnl - expected) / abs(expected) > 0.20:
        state["kill_switch_tripped"] = True
        state["halted_reason"] = (
            f"size check: broker net ${broker_pnl:+.2f} against ${expected:+.2f} expected "
            f"for {pos['units']:.2f} units -- volume does not price as assumed")
        if log:
            log("CTRADER " + state["halted_reason"])


def _grade(trade: dict, h1, rules: dict, conf: dict, level: float | None = None) -> dict:
    """Section 11's two checks on one planned trade, as a single verdict.

    ``grade`` is the A+/B confluence rating that goes on the line and into the
    journal; ``blocked`` is the order-block rule -- the trade's path to its own
    target running into a 1H level that has already rejected price repeatedly.
    Both are reads of closed hourly bars and neither can create a trade.
    """
    trigger = float(level if level is not None else trade["entry"])
    out = nitro.confluence(trigger, trade["side"], h1, trade["entry_at"], rules)
    out["blocked"] = False
    if bool(conf.get("rejected_zone_rule")):
        zone = nitro.into_rejected_zone(trade["entry"], trade["target"], trade["side"],
                                        h1, trade["entry_at"], rules)
        if zone["blocked"]:
            out["blocked"] = True
            out["why"] = zone["why"]
            out["zone"] = zone["level"]
    return out


def _track_slippage(state: dict, pos: dict, conf: dict) -> None:
    """Record how far the broker's fill sat from the price the rules assumed."""
    entry = float(pos["entry"])
    fill = float(pos.get("fill") or entry)
    if entry <= 0:
        return
    bps = (fill - entry) / entry * 10_000.0 * (1.0 if pos["side"] == "long" else -1.0)
    window = int(conf.get("slippage_window") or 50)
    track = [float(v) for v in (state.get("slippage_bps") or [])][-window:]
    track.append(round(bps, 4))
    state["slippage_bps"] = track


def _check_slippage_drift(state: dict, conf: dict, log=None) -> None:
    """H3: fifty demo fills that cost more than modelled is a stop, not a note."""
    window = int(conf.get("slippage_window") or 50)
    track = [float(v) for v in (state.get("slippage_bps") or [])]
    if len(track) < window:
        return
    drift = statistics.fmean(track[-window:])
    state["slippage_mean_bps"] = round(drift, 4)
    modelled = float((conf.get("costs") or {}).get("slip_bps") or 0.0)
    if drift > modelled + float(conf.get("slippage_tol_bps") or 2.0) \
            and not state.get("kill_switch_tripped"):
        state["kill_switch_tripped"] = True
        state["halted_reason"] = (
            f"slippage {drift:.2f} bps over the last {window} demo fills against "
            f"{modelled:.2f} bps modelled -- stop and diagnose")
        if log:
            log("CTRADER " + state["halted_reason"])


def _flag_newless_week(session: str, day: date, rec: dict, conf: dict, log=None) -> None:
    """F8: a week with no red-folder news is flagged as a chop week, once."""
    if not bool(conf.get("flag_newless_week")) or rec.get("news_flag"):
        return
    rec["news_flag"] = True
    cal = _calendar()
    news = cal.get("red_folder_news") or {}
    week = [date.fromordinal(day.toordinal() - day.weekday() + i) for i in range(5)]
    if any(news.get(d.isoformat()) for d in week):
        return
    rec["no_news_week"] = True
    if log:
        log(f"CTRADER {session} week has no red-folder news on file: expect chop "
            "(a documented expectation, not a filter)")


def _flatten_open(conf: dict, state: dict, rec: dict, session: str, feed,
                  now: datetime, log=None) -> None:
    """Close every position still open when the window ends. Costs are charged."""
    if not rec.get("open"):
        return
    last_px = None
    if feed is not None:
        try:
            m1, _h1 = feed.frames(now)
            if len(m1):
                last_px = float(m1["close"].iloc[-1])
        except Exception:
            last_px = None
    costs = execution.Costs(**conf["costs"])
    for key, pos in list(rec["open"].items()):
        exit_px = float(last_px if last_px is not None else pos["entry"])
        side = 1.0 if pos["side"] == "long" else -1.0
        units = float(pos.get("units") or 0.0)
        pnl = (exit_px - float(pos["entry"])) * units * side
        pnl -= costs.round_trip_cost(abs(float(pos["entry"]) * units))
        if conf["mode"] == "demo" and hasattr(feed, "transport") and pos.get("position_id"):
            closed = _close_on_demo(feed.transport, pos, log=log)
            _track_slippage(state, pos, conf)
            if closed is not None:
                pnl = closed
        pnl = round(pnl, 2)
        state["equity"] = round(float(state["equity"]) + pnl, 2)
        rec["trades"] = int(rec.get("trades") or 0) + 1
        if pnl > 0:
            rec["wins"] = int(rec.get("wins") or 0) + 1
        rec["deal_pnl"] = round(float(rec.get("deal_pnl") or 0.0) + pnl, 2)
        rec["open"].pop(key, None)
        rec["done"].append(key)
        _journal(now.date(), {**pos, "exit": exit_px, "why": "session end", "net": pnl})
        if log:
            log(f"CTRADER {conf['mode'].upper()} FLAT {session} {pos['side']} "
                f"@ {exit_px:.2f} net ${pnl:+,.2f}")


def _stand_down(conf: dict, state: dict, rec: dict, session: str, why: str,
                log, write: bool) -> dict:
    rec["line"] = f"CTRADER {session} {why}"
    state["last_line"] = rec["line"]
    if log:
        log(rec["line"])
    if write:
        save(state)
    return state


def _calendar() -> dict:
    try:
        return json.loads(CALENDAR_PATH.read_text())
    except (OSError, ValueError):
        return {}


def _calendar_for(session: str, conf: dict | None = None) -> dict:
    """The window's calendar: Sunday open for the Asian one, Monday rule opted in."""
    cal = _calendar()
    if session != "ny":
        cal = {**cal, "allow_weekend": True}
    if (conf or {}).get("require_monday_catalyst"):
        cal = {**cal, "require_monday_catalyst": True}
    return cal


# --------------------------------------------------------------------------- #
# logging
# --------------------------------------------------------------------------- #

def _line(conf: dict, state: dict, rec: dict, bias: str, skipped: list[str], feed) -> str:
    # The line says what actually happened, not what the config wishes: a demo
    # mode with no reachable transport has sent nothing, so it says so.
    armed = conf["mode"] == "demo" and hasattr(feed, "transport")
    mode = "DEMO" if armed else "PAPER"
    source = getattr(feed, "label", "unknown")
    sent = "orders on demo 5385798" if armed else "no order sent"
    net = (float(state["equity"]) / float(state["initial_equity"]) - 1.0) * 100.0
    bits = [f"CTRADER-{mode} {rec.get('day', '')} "
            f"{rec['trades']} trades {net:+.2f}% (bias {bias})"]
    bits.append(f"{source}, {sent}")
    if rec["open"]:
        first = next(iter(rec["open"].values()))
        bits.append(f"open {first['side']} @ {first['entry']:.2f}")
    elif rec["trades"]:
        bits.append(f"{rec['trades']} closed")
    elif skipped:
        top = max(set(skipped), key=skipped.count)
        bits.append(f"{len(skipped)} skips: {top}")
    else:
        bits.append("no setup yet")
    return " | ".join(bits)


def _journal(day: date, trade: dict) -> bool:
    """Append one closed trade, keyed so a re-run of the same setup cannot double it."""
    p = Path(JOURNAL_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    key = str(trade.get("setup") or "")
    if key and p.exists():
        for line in p.read_text().splitlines():
            try:
                if json.loads(line).get("setup") == key:
                    return False
            except ValueError:
                continue
    rec = {"day": day.isoformat(), "session": trade.get("session"), "symbol": "US100",
           "setup": key, "grade": trade.get("grade"), "level": trade.get("level", trade.get("entry")),
           "side": trade["side"], "tf": trade.get("tf"), "entry_at": str(trade.get("entry_at")),
           "entry": round(float(trade["entry"]), 4), "stop": round(float(trade["stop"]), 4),
           "target": round(float(trade["target"]), 4), "exit": round(float(trade["exit"]), 4),
           "why": trade["why"], "units": round(float(trade.get("units") or 0), 4),
           "risk_usd": trade.get("risk_usd"), "net_usd": round(float(trade["net"]), 2),
           "position_id": trade.get("position_id")}
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")
    return True


def _log_spread(day: date, session: str, quote: dict | None, conf: dict, rec: dict,
                now: datetime) -> None:
    """One spread sample a minute, so the cost figure is measured, not assumed."""
    if not quote:
        return
    last = rec.get("spread_at")
    if last and (now - datetime.fromisoformat(last)).total_seconds() < 60:
        return
    bid, ask = float(quote["bid"]), float(quote["ask"])
    if bid <= 0 or ask <= 0:
        return
    bps = (ask - bid) / bid * 10_000.0
    rec["spread_at"] = now.isoformat(timespec="seconds")
    rec["spread_samples"] = int(rec.get("spread_samples") or 0) + 1
    p = Path(SPREAD_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": now.isoformat(timespec="seconds"), "day": day.isoformat(),
                             "session": session, "bid": bid, "ask": ask,
                             "spread_points": round(ask - bid, 4),
                             "spread_bps": round(bps, 4)}) + "\n")


def _skip_keys(path: Path | None = None) -> set[str]:
    p = Path(path or SKIPS_PATH)
    if not p.exists():
        return set()
    try:
        return {str(json.loads(line).get("key")) for line in p.read_text().splitlines()
                if line.strip()}
    except (OSError, ValueError):
        return set()


def _log_skips(plan: nitro.Decision, session: str, conf: dict, now: datetime) -> int:
    """Append every declined setup with its levels. Read-only with respect to plans."""
    seen = _skip_keys()
    records = []
    for skip in plan.skips:
        # Every refusal is recorded, with or without a candle-3 window: a day-level
        # skip (no bias, calendar, pattern) is still a reason a trade did not happen.
        if "c3_start" in skip:
            key = "|".join([plan.day.isoformat(), session, str(skip.get("tf")),
                            str(skip.get("side")), str(skip.get("c3_start")),
                            str(skip.get("code"))])
        else:
            key = "|".join([plan.day.isoformat(), session, "day", str(skip.get("code"))])
        if key in seen:
            continue
        records.append({"key": key, "logged_at": now.isoformat(timespec="seconds"),
                        "day": plan.day.isoformat(), "session": session,
                        "symbol": conf["symbol"], "reason": skip.get("code"),
                        "why": skip.get("why"), "timeframe": skip.get("tf"),
                        "setup_side": skip.get("side"), "bias": skip.get("bias"),
                        "c3_start": skip.get("c3_start"), "c3_end": skip.get("c3_end"),
                        "level": skip.get("level"), "tp": skip.get("tp"),
                        "entry": skip.get("entry"), "stop": skip.get("stop"),
                        "risk_pct": skip.get("risk_pct")})
    if not records:
        return 0
    try:
        p = Path(SKIPS_PATH)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec) + "\n")
    except OSError:
        return 0
    return len(records)


def _write_line(text: str) -> None:
    if not text:
        return
    p = Path(SUMMARY_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(text + "\n")
    tmp.replace(p)


def spread_summary(path: Path | None = None) -> dict:
    """Median and worst spread from what the demo feed actually quoted."""
    p = Path(path or SPREAD_PATH)
    values = []
    if p.exists():
        for line in p.read_text().splitlines():
            try:
                values.append(float(json.loads(line)["spread_bps"]))
            except (ValueError, KeyError, TypeError):
                continue
    if not values:
        return {"samples": 0, "median_bps": None, "max_bps": None}
    return {"samples": len(values), "median_bps": round(statistics.median(values), 3),
            "max_bps": round(max(values), 3)}


# --------------------------------------------------------------------------- #
# the loop and the job
# --------------------------------------------------------------------------- #

def loop(cfg: dict | None, session: str, log=None, until: datetime | None = None,
         interval: float = 15.0, now_fn=_now_et, feed=None, symbol=None) -> dict:
    """Poll one window until its flat, then stop. The job is short by design."""
    conf = _conf(cfg)
    state = load() or _fresh(conf)
    day = now_fn().date()
    _start, _cutoff, flat = session_times(conf, session, day)
    until = until or (flat + pd.Timedelta(minutes=2)).to_pydatetime()
    if log:
        log(f"CTRADER {session} loop start, flat {flat:%H:%M} ET")
    while now_fn() < until:
        try:
            state = poll_once(cfg, session, state=state, feed=feed, symbol=symbol, log=log)
        except Exception as exc:                 # one bad poll must not end the window
            if log:
                log(f"CTRADER {session} poll failed: {type(exc).__name__}: {exc}")
        if log:
            log.flush()
        time.sleep(interval)
    save(state)
    _write_line(state.get("last_line", ""))
    if log:
        log(f"CTRADER {session} loop end: {state.get('last_line', '')}")
    return state


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Nitro CRT lane on US100 (demo only)")
    ap.add_argument("--session", default="both", choices=["none", "ny", "asian", "both"])
    ap.add_argument("--source", default="auto", choices=["auto", "ctrader", "yahoo"])
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    import bot
    log = bot.Logger(_now_et().strftime("%Y%m%dT%H%M%SZ") + "-ctrader")
    try:
        cfg = bot.load_config(args.config, require_keys=False)
    except SystemExit as exc:
        log(str(exc))
        log.flush()
        return 2

    conf = _conf(cfg)
    try:
        sessions = selected_sessions(conf, args.session,
                                     looping=not (args.once or args.dry_run))
    except ValueError as exc:
        log(f"CTRADER {exc}")
        log.flush()
        return 2
    if not sessions:
        log("CTRADER no session selected -- nothing to do")
        log.flush()
        return 0

    state = load() or _fresh(conf)
    feed, symbol = None, None
    if args.once or args.dry_run:
        for name in sessions:
            feed, symbol = build_feed(conf, args.source, log=log)
            state = poll_once(cfg, name, state=state, feed=feed, symbol=symbol, log=log,
                              write=not args.dry_run)
        if not args.dry_run:
            _write_line(state.get("last_line", ""))
        log(f"CTRADER {state.get('last_line', '')}")
        log.flush()
        if symbol is not None:
            log(f"CTRADER spread so far: {spread_summary()}")
        return 0

    feed, symbol = build_feed(conf, args.source, log=log)
    for name in sessions:
        state = loop(cfg, name, log=log, feed=feed, symbol=symbol)
        log(f"CTRADER {name}: {state.get('last_line', '')}")
    log(f"CTRADER spread so far: {spread_summary()}")
    log.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
