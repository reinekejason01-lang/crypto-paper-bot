"""Nitro Trades CRT, implemented literally from the build spec.

This module is the strategy, not a framework: every rule here traces to a
numbered section of `nitro-crt-bot-spec.md`. It is pure -- bars in, decisions
out -- so the backtest and the live paper lane run the same code and the tests
can pin each rule with a synthetic candle.

Layers (spec section 1):

* context  -- 1 hour: pivots, the last closed 1h candle's range, the bias state
* setup    -- 15m / 30m / 1h: the three-candle CRT
* execution-- 1 minute: the break of candle 2's opposite extreme inside candle 3

Closed bars only. `closed_only()` drops the forming bar and every function below
takes bars that are already closed; C1 and C2 are therefore never a live candle.

Nothing here places an order, sizes a trade against a broker, or touches a
secret. Sizing and the guard rail live in execution.Engine and the lane.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

TZ = ZoneInfo("America/New_York")

#: Spec section 8. All thresholds live in config; these are the starting values
#: the spec names, not constants baked into the logic.
DEFAULTS = {
    "setup_timeframes": [15, 30, 60],     # minutes
    "pivot_k": 2,
    "rejection_body": 0.55,               # body share of range (tune 0.45-0.70)
    "no_bias_policy": "SKIP",             # SKIP | FIRST_ANY_DIRECTION
    "entry_style": "DIRECT",              # DIRECT | REBREAK
    "target_r": 1.5,                      # spec section 6.2: R is derived, not chosen
    "min_stop_pct": 0.05,                 # skip if the stop is tighter than this
    "risk_per_trade_pct": 0.75,
    "max_trades_per_day": 2,
    "session": {"start": "09:30", "entry_cutoff": "12:00", "flat": "13:00"},
    "chop": {"bars": 20, "flip_bars": 30, "wick_ratio": 0.65, "body_ratio": 0.35},
    "asian_fallback": False,
}

#: NYSE holidays by rule (spec section 9 wants data, not a live scrape). The
#: rules below are computable for any year; a half day closes at 13:00 ET.
_HOLIDAY_RULES = ("new_year", "mlk", "presidents", "good_friday", "memorial",
                  "juneteenth", "independence", "labor", "thanksgiving", "christmas")


# --------------------------------------------------------------------------- #
# bars and time
# --------------------------------------------------------------------------- #

def _hm(value: str) -> time:
    hh, mm = str(value).split(":")
    return time(int(hh), int(mm))


def in_window(ts: pd.Timestamp, start: str, end: str) -> bool:
    t = ts.timetz().replace(tzinfo=None) if ts.tzinfo else ts.time()
    return _hm(start) <= t < _hm(end)


def closed_only(df: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """Drop the bar that is still forming.

    A bar stamped 09:31 with a 1-minute timeframe is closed at 09:32. Anything
    whose close time is after `now` cannot be used for a decision.
    """
    if df is None or df.empty:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    d = df.copy()
    if d.index.tz is None:
        d.index = d.index.tz_localize("UTC")
    d.index = d.index.tz_convert(TZ)
    d = d.sort_index()
    if now is None:
        return d
    now = now if now.tzinfo else now.replace(tzinfo=TZ)
    freq = pd.infer_freq(d.index[:5]) if len(d) >= 5 else None
    minutes = {"1min": 1, "5min": 5, "15min": 15, "30min": 30, "1h": 60,
               "60min": 60}.get(freq, 1)
    closes = d.index + pd.Timedelta(minutes=minutes)
    return d.loc[closes <= now.astimezone(TZ)]


def resample(df: pd.DataFrame, minutes: int) -> pd.DataFrame:
    """Build a higher timeframe from the execution bars, right-labelled."""
    if df.empty:
        return df
    rule = f"{minutes}min"
    out = df.resample(rule, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    return out.dropna()


def bar_times(df: pd.DataFrame) -> pd.DatetimeIndex:
    return df.index


# --------------------------------------------------------------------------- #
# section 2: pivots and levels
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Pivot:
    at: pd.Timestamp          # start of the pivot bar
    price: float
    confirmed_at: pd.Timestamp  # when k further bars had closed
    side: str                 # "high" | "low"


_PIVOT_CACHE: dict = {}


def _content_key(df: pd.DataFrame, k: int) -> str:
    """A key that depends on the bars, not on the object's address.

    Keying a cache on `id(df)` is a correctness bug: CPython reuses addresses,
    so a new frame can inherit a dead frame's pivots. This hashes the actual
    high/low columns, so the same bars always hit and different bars never do.
    """
    digest = hashlib.blake2b(digest_size=16)
    digest.update(np.ascontiguousarray(df[["high", "low"]].to_numpy(float)).tobytes())
    digest.update(np.ascontiguousarray(df.index.values.astype("int64")).tobytes())
    digest.update(str(int(k)).encode())
    return digest.hexdigest()


def pivots(h1: pd.DataFrame, k: int = 2) -> list[Pivot]:
    """Swing points, confirmed only after k bars on each side have closed."""
    key = _content_key(h1, k)
    if key in _PIVOT_CACHE:
        return _PIVOT_CACHE[key]
    if len(_PIVOT_CACHE) > 64:      # a session's polls must not grow this forever
        _PIVOT_CACHE.clear()
    out: list[Pivot] = []
    if len(h1) < 2 * k + 1:
        return out
    high = h1["high"].to_numpy(float)
    low = h1["low"].to_numpy(float)
    idx = h1.index
    span = pd.Timedelta(hours=1)
    for i in range(k, len(h1) - k):
        window_hi = high[i - k:i + k + 1]
        window_lo = low[i - k:i + k + 1]
        confirmed = idx[i + k] + span
        if high[i] == window_hi.max() and (window_hi == high[i]).sum() == 1:
            out.append(Pivot(idx[i], float(high[i]), confirmed, "high"))
        if low[i] == window_lo.min() and (window_lo == low[i]).sum() == 1:
            out.append(Pivot(idx[i], float(low[i]), confirmed, "low"))
    _PIVOT_CACHE[key] = out
    return out


def live_levels(h1: pd.DataFrame, at: pd.Timestamp, k: int = 2) -> dict:
    """The most recent untapped pivot above and below, plus the last 1h range.

    A level dies when a closed bar closes beyond it (spec section 2.1); the next
    pivot on that side replaces it. Levels confirmed after `at` do not exist yet.
    """
    at = at if at.tzinfo else at.tz_localize(TZ)
    done = h1.loc[h1.index + pd.Timedelta(hours=1) <= at]
    if len(done) < 2 * k + 1:
        return {"high": None, "low": None, "range_high": None, "range_low": None}
    confirmed = [p for p in pivots(done, k) if p.confirmed_at <= at]
    closes = done["close"].to_numpy(float)
    stamps = done.index

    def _live(side: str) -> float | None:
        for p in reversed([c for c in confirmed if c.side == side]):
            after = stamps > p.at
            if after.any():
                beyond = (closes[after] > p.price) if side == "high" else (closes[after] < p.price)
                if beyond.any():
                    continue      # already tapped by a close: dead
            return float(p.price)
        return None

    last = done.iloc[-1]
    return {"high": _live("high"), "low": _live("low"),
            "range_high": float(last["high"]), "range_low": float(last["low"])}


# --------------------------------------------------------------------------- #
# section 3: the bias state machine
# --------------------------------------------------------------------------- #

def rejection_strength(bar: pd.Series) -> dict:
    """Body share of the range and where the close sits in the bar."""
    rng = float(bar["high"]) - float(bar["low"])
    if rng <= 0:
        return {"body": 0.0, "close_pos": 0.5, "bull": False, "bear": False}
    body = abs(float(bar["close"]) - float(bar["open"])) / rng
    close_pos = (float(bar["close"]) - float(bar["low"])) / rng
    return {"body": body, "close_pos": close_pos, "bull": True, "bear": True}


def _strong_bull(bar: pd.Series, threshold: float) -> bool:
    r = rejection_strength(bar)
    return float(bar["close"]) > float(bar["open"]) and r["body"] >= threshold \
        and r["close_pos"] >= 2.0 / 3.0


def _strong_bear(bar: pd.Series, threshold: float) -> bool:
    r = rejection_strength(bar)
    return float(bar["close"]) < float(bar["open"]) and r["body"] >= threshold \
        and r["close_pos"] <= 1.0 / 3.0


def bias_state(h1: pd.DataFrame, at: pd.Timestamp, cfg: dict | None = None) -> dict:
    """BULL / BEAR / NONE from the most recent sweep of a live 1h level.

    It is not higher-highs: a sweep of the live low that prints a strong bullish
    rejection is BULL; a sweep of the live high that closes back below it with a
    strong bearish rejection is BEAR. A flip is allowed by construction -- the
    most recent qualifying sweep, in either direction, is the state.

    Only the last 240 closed hourly bars are scanned: a sweep from a week ago is
    not the current state, and scanning years of bars for one answer is how a
    live lane misses its entry.
    """
    conf = {**DEFAULTS, **(cfg or {})}
    at = at if at.tzinfo else at.tz_localize(TZ)
    k = int(conf["pivot_k"])
    closes = h1.index + pd.Timedelta(hours=1)
    done = h1.loc[closes <= at]
    if len(done) < 2 * k + 1:
        return {"state": "NONE", "why": "not enough closed hourly bars"}
    recent = done.iloc[-240:]
    near = [p for p in pivots(h1, k)
            if p.confirmed_at <= at and p.at >= recent.index[0] - pd.Timedelta(hours=1)]
    if not near:
        return {"state": "NONE", "why": "no confirmed pivot"}

    threshold = float(conf["rejection_body"])
    opens = recent["open"].to_numpy(float)
    highs = recent["high"].to_numpy(float)
    lows = recent["low"].to_numpy(float)
    closes_ = recent["close"].to_numpy(float)
    stamps = recent.index

    latest = None
    for i in range(len(recent)):
        rng = highs[i] - lows[i]
        if rng <= 0:
            continue
        body = abs(closes_[i] - opens[i]) / rng
        pos = (closes_[i] - lows[i]) / rng
        for p in near:
            if p.at > stamps[i]:
                continue
            if (p.side == "low" and lows[i] < p.price and closes_[i] > p.price
                    and closes_[i] > opens[i] and body >= threshold and pos >= 2 / 3):
                latest = ("BULL", stamps[i], p.price, "swept 1h low and rejected up")
            elif (p.side == "high" and highs[i] > p.price and closes_[i] < p.price
                  and closes_[i] < opens[i] and body >= threshold and pos <= 1 / 3):
                latest = ("BEAR", stamps[i], p.price, "swept 1h high and rejected down")
    if latest is None:
        return {"state": "NONE", "why": "no qualifying sweep of a live level"}
    return {"state": latest[0], "why": latest[3], "at": str(latest[1]), "level": latest[2]}


# --------------------------------------------------------------------------- #
# section 4: the CRT detector
# --------------------------------------------------------------------------- #

@dataclass
class Setup:
    side: str
    timeframe: int
    c1: pd.Series
    c2: pd.Series
    c3_start: pd.Timestamp
    c3_end: pd.Timestamp
    level: float                 # c2's opposite extreme: the entry trigger
    target: float                # c1's opposite extreme
    range_width: float

    def key(self) -> str:
        return f"{self.side}-{self.timeframe}-{self.c3_start.isoformat()}"


def crt(bars: pd.DataFrame, cfg: dict | None = None) -> Setup | None:
    """The last two closed bars of a setup timeframe, read as C1 and C2.

    long_ok  = c2.low < c1.low  and c2.close > c1.low  and c2.high < c1.high
    short_ok = c2.high > c1.high and c2.close < c1.high and c2.low  > c1.low

    The `c2.high < c1.high` / `c2.low > c1.low` guards are what make it one side
    only: a candle that sweeps both sides is indecision. C2 must also close back
    inside C1 -- a close outside is a breakout, not a sweep.
    """
    if bars is None or len(bars) < 2:
        return None
    del cfg          # thresholds live in the caller; the detector has none
    c1, c2 = bars.iloc[-2], bars.iloc[-1]
    span = bars.index[-1] - bars.index[-2]
    c3_start = bars.index[-1] + span
    c3_end = c3_start + span
    width = float(c1["high"]) - float(c1["low"])

    long_ok = (float(c2["low"]) <= float(c1["low"])
               and float(c2["close"]) > float(c1["low"])
               and float(c2["high"]) < float(c1["high"]))
    short_ok = (float(c2["high"]) >= float(c1["high"])
                and float(c2["close"]) < float(c1["high"])
                and float(c2["low"]) > float(c1["low"]))
    if long_ok and short_ok:      # not reachable with the guards, kept explicit
        return None
    if long_ok:
        return Setup("long", int(span.total_seconds() // 60), c1, c2, c3_start, c3_end,
                     float(c2["high"]), float(c1["high"]), width)
    if short_ok:
        return Setup("short", int(span.total_seconds() // 60), c1, c2, c3_start, c3_end,
                     float(c2["low"]), float(c1["low"]), width)
    return None


def pick_setup(setups: list[Setup]) -> Setup | None:
    """First to form wins; on the same bar, the tightest range (spec 4)."""
    valid = [s for s in setups if s is not None]
    if not valid:
        return None
    return min(valid, key=lambda s: (s.c3_start, s.range_width))


# --------------------------------------------------------------------------- #
# section 5 and 6: the entry, the stop, the target
# --------------------------------------------------------------------------- #

def trigger(bars: pd.DataFrame, setup: Setup, style: str = "DIRECT") -> dict | None:
    """The 1-minute break of C2's opposite extreme, inside candle 3 only.

    DIRECT enters on the first close beyond the level. REBREAK needs the first
    break to fail back through the level and a second close beyond it; one retry
    maximum, then the setup is dead.
    """
    window = bars[(bars.index >= setup.c3_start) & (bars.index < setup.c3_end)]
    if window.empty:
        return None
    beyond = (window["close"] > setup.level) if setup.side == "long" \
        else (window["close"] < setup.level)
    hits = window.loc[beyond]
    if hits.empty:
        return None
    first_at = hits.index[0]
    if style != "REBREAK":
        return {"at": first_at, "price": float(hits["close"].iloc[0])}

    back = window.loc[window.index > first_at]
    inside = (back["close"] < setup.level) if setup.side == "long" \
        else (back["close"] > setup.level)
    if not inside.any():
        return None
    after = back.loc[back.index > inside.index[0]]
    again = after.loc[after["close"] > setup.level] if setup.side == "long" \
        else after.loc[after["close"] < setup.level]
    if again.empty:
        return None
    return {"at": again.index[0], "price": float(again["close"].iloc[0])}


def stop_and_target(entry: float, setup: Setup, target_r: float = 1.5) -> dict:
    """TP is candle 1's opposite extreme; the stop is derived so the trade is 1.5R.

    The stop is NOT beyond C2's wick: spec section 6.2 sets the target first and
    derives the stop from it. `ok` is False when the geometry is impossible --
    the target already behind the entry, or a non-positive risk.
    """
    if setup.side == "long":
        dist = setup.target - entry
        if dist <= 0:
            return {"ok": False, "why": "target is behind the entry"}
        risk = dist / target_r
        return {"ok": True, "target": setup.target, "stop": entry - risk,
                "risk": risk, "reward": dist}
    dist = entry - setup.target
    if dist <= 0:
        return {"ok": False, "why": "target is behind the entry"}
    risk = dist / target_r
    return {"ok": True, "target": setup.target, "stop": entry + risk,
            "risk": risk, "reward": dist}


# --------------------------------------------------------------------------- #
# section 8: chop score
# --------------------------------------------------------------------------- #

def chop_score(m1: pd.DataFrame, cfg: dict | None = None) -> dict:
    """Wick share, body share and direction flips over closed 1-minute bars."""
    conf = {**DEFAULTS, **(cfg or {})}["chop"]
    n = int(conf["bars"])
    if len(m1) < n:
        return {"reject": False, "why": "not enough 1-minute bars to score chop",
                "wick_ratio": None, "body_ratio": None, "flip_rate": None}
    window = m1.iloc[-n:]
    rng = (window["high"] - window["low"]).to_numpy(float)
    body = (window["close"] - window["open"]).abs().to_numpy(float)
    live = rng > 0
    wick_ratio = float(((rng - body)[live] / rng[live]).mean()) if live.any() else 0.0
    body_ratio = float((body[live] / rng[live]).mean()) if live.any() else 0.0
    flips = int((np.sign(window["close"] - window["open"]).diff().fillna(0) != 0).sum())
    reject = wick_ratio > float(conf["wick_ratio"]) and body_ratio < float(conf["body_ratio"])
    return {"reject": reject, "wick_ratio": wick_ratio, "body_ratio": body_ratio,
            "flip_rate": flips / max(len(window), 1),
            "why": "choppy 1-minute action" if reject else ""}


# --------------------------------------------------------------------------- #
# section 9: the calendar
# --------------------------------------------------------------------------- #

def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    offset = (weekday - d.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    d = date(year, month, 1) + pd.offsets.MonthEnd(0)
    offset = (d.weekday() - weekday) % 7
    return d - pd.Timedelta(days=offset)


def _easter(year: int) -> date:
    """Anonymous Gregorian algorithm -- Good Friday is Easter minus two days."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def market_holidays(year: int) -> dict[date, str]:
    """NYSE closures and half days, by rule rather than by scrape."""
    easter = _easter(year)
    days = {
        date(year, 1, 1): "New Year",
        _nth_weekday(year, 1, 0, 3): "MLK Day",
        _nth_weekday(year, 2, 0, 3): "Presidents Day",
        easter - pd.Timedelta(days=2): "Good Friday",
        _last_weekday(year, 5, 0): "Memorial Day",
        date(year, 6, 19): "Juneteenth",
        date(year, 7, 4): "Independence Day",
        _nth_weekday(year, 9, 0, 1): "Labor Day",
        _nth_weekday(year, 11, 3, 4): "Thanksgiving",
        date(year, 12, 25): "Christmas",
    }
    fixed = {}
    for d, name in days.items():
        if isinstance(d, pd.Timestamp):
            d = d.date()
        if d.weekday() == 5:
            d = d - pd.Timedelta(days=1)
        elif d.weekday() == 6:
            d = d + pd.Timedelta(days=1)
        fixed[d] = name
    half = {
        _nth_weekday(year, 11, 3, 4) + pd.Timedelta(days=1): "half day after Thanksgiving",
        date(year, 12, 24): "Christmas Eve half day",
    }
    return {**fixed, **{d: name + " (half day)" for d, name in half.items()
                        if isinstance(d, date) and d.weekday() < 5}}


def calendar_gate(day: date, calendar: dict | None = None) -> dict:
    """Section 9's morning routine, failing safe on anything unknown.

    Unknown news is ALLOWED and recorded -- a filter that silently blocks every
    Monday because a scrape returned nothing would be worse than no filter.
    """
    cal = calendar or {}
    holidays = {**market_holidays(day.year), **(cal.get("holidays") or {})}
    label = holidays.get(day) or holidays.get(day.isoformat())
    if label:
        return {"skip": True, "why": f"{label}", "unknown": []}
    # The Sunday futures open is a real session for the overnight window, so a
    # caller may ask for it explicitly. The default is unchanged: weekends skip.
    if day.weekday() >= 5 and not cal.get("allow_weekend"):
        return {"skip": True, "why": "weekend", "unknown": []}
    fomc = set(cal.get("fomc") or [])
    unknown = []
    if not fomc:
        unknown.append("FOMC calendar not supplied")
    elif day.isoformat() in fomc:
        return {"skip": True, "why": "FOMC day", "unknown": []}
    news = cal.get("red_folder_news")
    if news is None:
        unknown.append("red-folder news unknown -- allowed to trade")
    elif day.weekday() == 0 and not news.get(day.isoformat()):
        return {"skip": True, "why": "Monday with no red-folder news", "unknown": []}
    return {"skip": False, "why": "", "unknown": unknown}


# --------------------------------------------------------------------------- #
# section 10 / 11: the session plan and the skip log
# --------------------------------------------------------------------------- #

@dataclass
class Decision:
    """One session's worth of decisions, including every refusal and its reason."""

    day: date
    bias: dict = field(default_factory=lambda: {"state": "NONE", "why": ""})
    trades: list[dict] = field(default_factory=list)
    skips: list[dict] = field(default_factory=list)
    chop: dict = field(default_factory=dict)
    calendar: dict = field(default_factory=dict)

    def skip(self, code: str, why: str, **extra) -> None:
        self.skips.append({"code": code, "why": why, **extra})


def session_window(day: date, cfg: dict | None = None) -> tuple[pd.Timestamp, pd.Timestamp]:
    conf = {**DEFAULTS, **(cfg or {})}["session"]
    start = pd.Timestamp(datetime.combine(day, _hm(conf["start"])), tz=TZ)
    flat = pd.Timestamp(datetime.combine(day, _hm(conf["flat"])), tz=TZ)
    return start, flat


# --------------------------------------------------------------------------- #
# the session, assembled
# --------------------------------------------------------------------------- #

def setup_levels(session: pd.DataFrame, setup: Setup, style: str = "DIRECT",
                 target_r: float = 1.5) -> dict:
    """The prices CRT would have used for a setup that was just declined.

    Logging only. It is called after a setup has already lost -- wrong bias,
    chop, a tight stop, the trade cap -- so the skip log keeps the numbers
    those refusals threw away: the trigger level, candle 3's window, and the
    entry/stop/target the rules would have produced.

    It reads bars and returns a dictionary. It cannot create a trade, cannot
    touch one, and is never consulted by a decision that still has a chance.
    """
    hit = trigger(session, setup, style)
    price = float(setup.level)
    out: dict = {"c1_at": str(setup.c1.name), "c2_at": str(setup.c2.name),
                 "c3_start": str(setup.c3_start), "c3_end": str(setup.c3_end),
                 "level": round(float(setup.level), 4),
                 "tp": round(float(setup.target), 4),
                 "triggered": hit is not None}
    if hit is not None:
        out["trigger_at"] = str(hit["at"])
        out["trigger_price"] = round(float(hit["price"]), 4)
        after = session.loc[session.index > hit["at"]]
        if not after.empty:
            price = float(after["open"].iloc[0])
            out["entry_at"] = str(after.index[0])
    out["entry"] = round(price, 4)
    geom = stop_and_target(price, setup, target_r)
    if geom["ok"]:
        out["stop"] = round(float(geom["stop"]), 4)
        out["risk"] = round(float(geom["risk"]), 4)
        out["risk_pct"] = round(float(geom["risk"]) / price * 100.0, 4)
    else:
        out["stop"] = None
        out["geometry"] = geom["why"]
    return out


def walk_exit(m1: pd.DataFrame, entry_at: pd.Timestamp, side: str, entry: float,
              stop: float, target: float, flat_at: pd.Timestamp) -> dict:
    """Resolve one trade on closed execution bars. No management, as specified.

    A bar that touches both levels is booked as the stop: a 1-minute bar cannot
    say which came first, and the pessimistic reading is the honest one.
    """
    after = m1.loc[m1.index > entry_at]
    for ts, bar in after.iterrows():
        if ts >= flat_at:
            return {"exit_at": ts, "exit": float(bar["open"]), "why": "session end"}
        hi, lo = float(bar["high"]), float(bar["low"])
        if side == "long":
            if lo <= stop:
                return {"exit_at": ts, "exit": stop, "why": "stop"}
            if hi >= target:
                return {"exit_at": ts, "exit": target, "why": "target"}
        else:
            if hi >= stop:
                return {"exit_at": ts, "exit": stop, "why": "stop"}
            if lo <= target:
                return {"exit_at": ts, "exit": target, "why": "target"}
    if after.empty:
        return {"exit_at": entry_at, "exit": entry, "why": "no bars after entry"}
    last = after.iloc[-1]
    return {"exit_at": after.index[-1], "exit": float(last["close"]), "why": "session end"}


def plan_session(m1: pd.DataFrame, h1: pd.DataFrame, day: date, cfg: dict | None = None,
                 calendar: dict | None = None) -> Decision:
    """Everything the session decided, trades and refusals alike.

    `m1` may be the whole session (backtest) or only the bars closed so far (the
    live lane): it never reads a forming bar, so calling it again as the session
    grows can only add decisions, never change an old one.
    """
    conf = {**DEFAULTS, **(cfg or {})}
    d = Decision(day=day)
    d.calendar = cal = calendar_gate(day, calendar)
    if cal["skip"]:
        d.skip("calendar", cal["why"])
        return d
    if m1 is None or m1.empty:
        d.skip("no data", "no execution bars for the session")
        return d

    start, flat = session_window(day, conf)
    cutoff = pd.Timestamp(datetime.combine(day, _hm(conf["session"]["entry_cutoff"])), tz=TZ)
    session = m1.loc[(m1.index >= start) & (m1.index < flat)]
    if session.empty:
        d.skip("no data", "no execution bars inside the session window")
        return d

    # The bias can only change when an hourly bar closes, so the cache key is
    # the number of closed hourly bars, not the wall-clock minute.
    close_ns = (h1.index + pd.Timedelta(hours=1)).tz_convert("UTC").tz_localize(None).to_numpy()
    memo: dict = {}

    def bias_at(when: pd.Timestamp) -> dict:
        stamp = pd.Timestamp(when)
        probe = stamp.tz_convert("UTC").tz_localize(None).to_datetime64()
        n = int(np.searchsorted(close_ns, probe, side="right"))
        if n not in memo:
            memo[n] = bias_state(h1, stamp, conf)
        return memo[n]

    d.bias = bias_at(start)
    policy_ok = d.bias["state"] != "NONE" or conf["no_bias_policy"] == "FIRST_ANY_DIRECTION"
    if not policy_ok:
        d.skip("no bias", d.bias["why"])

    candidates: list[tuple[Setup, pd.DataFrame]] = []
    for tf in conf["setup_timeframes"]:
        bars = resample(session, int(tf))
        if len(bars) < 3:
            continue
        for i in range(2, len(bars)):
            pair = bars.iloc[i - 2:i]
            setup = crt(pair)
            if setup is None:
                continue
            if setup.c3_start < start or setup.c3_end > cutoff:
                d.skip("session", "candle 3 falls outside the entry window",
                       tf=tf, side=setup.side, c3_start=str(setup.c3_start),
                       c3_end=str(setup.c3_end))
                continue
            if not policy_ok:
                continue
            want = "BULL" if setup.side == "long" else "BEAR"
            here = bias_at(setup.c3_start)
            if here["state"] != want and conf["no_bias_policy"] == "SKIP":
                # Declined. Keep what the refusal threw away: the levels the
                # rules would have used had the bias agreed. Logging only --
                # `continue` below is unchanged, so the decision is unchanged.
                d.skip("wrong direction", f"bias {here['state']} against a {setup.side}",
                       tf=tf, side=setup.side, bias=here["state"],
                       bias_level=here.get("level"), bias_at=here.get("at"),
                       **setup_levels(session, setup, conf["entry_style"],
                                      float(conf["target_r"])))
                continue
            candidates.append((setup, session))

    if not candidates:
        if not any(s["code"] in ("no bias", "wrong direction") for s in d.skips):
            d.skip("no setup", "no valid three-candle CRT on 15m/30m/1h")
        return d

    candidates.sort(key=lambda c: (c[0].c3_start, c[0].range_width))
    taken = 0
    for setup, bars in candidates:
        if taken >= int(conf["max_trades_per_day"]):
            d.skip("trade cap", f"already at {conf['max_trades_per_day']} trades today",
                   tf=setup.timeframe, side=setup.side,
                   **setup_levels(session, setup, conf["entry_style"],
                                  float(conf["target_r"])))
            continue
        if any(t["setup"] == setup.key() for t in d.trades):
            continue
        # The trigger is read on the execution bars, and the fill is the next
        # execution bar's open -- never the setup timeframe's bar, whose close
        # is the signal rather than a price anybody could have paid.
        hit = trigger(bars, setup, conf["entry_style"])
        if hit is None:
            d.skip("no entry", "candle 3 closed without a break of candle 2", tf=setup.timeframe,
                   side=setup.side, c3=str(setup.c3_start),
                   **setup_levels(session, setup, conf["entry_style"],
                                  float(conf["target_r"])))
            continue
        after = bars.loc[bars.index > hit["at"]]
        if after.empty:
            d.skip("no entry", "no closed bar after the trigger to fill on",
                   tf=setup.timeframe, side=setup.side)
            continue
        entry_at = after.index[0]
        entry = float(after["open"].iloc[0])
        if entry_at >= flat:
            d.skip("session", "fill would land after the cutoff", tf=setup.timeframe)
            continue
        chop = chop_score(session.loc[session.index <= hit["at"]], conf)
        d.chop = chop
        if chop["reject"]:
            d.skip("chop", chop["why"], tf=setup.timeframe, side=setup.side,
                   **setup_levels(session, setup, conf["entry_style"],
                                  float(conf["target_r"])))
            continue
        geom = stop_and_target(entry, setup, float(conf["target_r"]))
        if not geom["ok"]:
            d.skip("geometry", geom["why"], tf=setup.timeframe, side=setup.side,
                   **setup_levels(session, setup, conf["entry_style"],
                                  float(conf["target_r"])))
            continue
        if geom["risk"] / entry * 100.0 < float(conf["min_stop_pct"]):
            d.skip("stop too tight", f"{geom['risk'] / entry * 100:.3f}% under the "
                                     f"{conf['min_stop_pct']}% floor", tf=setup.timeframe,
                   side=setup.side, entry=round(entry, 4), stop=round(float(geom["stop"]), 4),
                   tp=round(float(geom["target"]), 4), risk=round(float(geom["risk"]), 4),
                   risk_pct=round(float(geom["risk"]) / entry * 100.0, 4),
                   triggered=True, c3_start=str(setup.c3_start), c3_end=str(setup.c3_end))
            continue
        out = walk_exit(session, entry_at, setup.side, entry, geom["stop"],
                        geom["target"], flat)
        d.trades.append({
            "setup": setup.key(), "side": setup.side, "tf": setup.timeframe,
            "c3": str(setup.c3_start), "entry_at": entry_at, "entry": entry,
            "stop": geom["stop"], "target": geom["target"], "risk": geom["risk"],
            "exit_at": out["exit_at"], "exit": out["exit"], "why": out["why"],
            "r": (out["exit"] - entry) / geom["risk"] * (1 if setup.side == "long" else -1),
        })
        taken += 1
    return d
