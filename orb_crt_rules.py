"""The locked CRT and ORB rules for the ETF lane, US regular session.

Pure functions over 5-minute bars: no network, no state, no orders. The
re-test in research/orb_crt_etf.py and the paper lane in orb_crt_lane.py call
the same functions, so the measured numbers describe exactly what the bot does.

Session rules (locked with the head-to-head result):

* New York regular session only, 09:30-16:00 ET. Pre-market and after-hours
  bars are dropped before anything is computed.
* C1 is the 09:30-10:00 ET candle and C2 is the 10:00-10:30 ET candle, built
  from the 5-minute bars. A day without both is skipped, not approximated.
* No new entry after 15:30 ET; every position is flat at the 16:00 ET close.
* At most one trade per market per day: the first valid setup wins and the
  market is finished once that trade closes, win or lose.

CRT (the head-to-head winner): a sweep of one side of C1 that closes back
inside C1 arms the setup; entry is the first 5-minute close beyond C2's other
extreme; the stop is C2's far extreme; the target is 1.5R.

ORB: entry is the first 5-minute close beyond C1; the stop is the breakout
candle's wick (or the range midpoint, as a locked variant); the target is
1.5R or 2R, with an optional 90-minute time exit.

Bias filter: longs need a bullish higher-timeframe reading and shorts a
bearish one. Two readings are locked and measured separately -- 1-hour
structure (higher highs and higher lows vs lower highs and lower lows over the
last six completed hourly bars) and the 1-hour EMA(20) regime.

Fills: by default the entry fills at the open of the bar AFTER the signal
close, so a decision never uses a price from the bar that produced it. The
study also runs the optimistic close-fill for the winner so the size of that
assumption is visible.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

TZ = "America/New_York"
BAR = pd.Timedelta(minutes=5)
OPEN_ET = (9, 30)
C1_END = (10, 0)
C2_END = (10, 30)
ENTRY_CUTOFF = (15, 30)
SESSION_END = (16, 0)
BIAS_LOOK = 6          # completed hourly bars used by the structure reading
BIAS_EMA_N = 20


@dataclass(frozen=True)
class Setup:
    """One locked run: a rule, a bias reading, and its stop/target choice."""

    name: str
    rule: str = "crt"          # "crt" | "orb"
    bias: str = "none"         # "none" | "structure" | "ema"
    stop: str = "c2_far"       # "c2_far" (CRT) | "wick" | "mid" (ORB)
    target_r: float = 1.5
    minutes: int | None = None  # time exit counted from entry; None = hold to 16:00

    def describe(self) -> str:
        bits = [self.rule.upper()]
        if self.bias != "none":
            bits.append(f"bias={self.bias}")
        bits.append(f"stop={self.stop}")
        if self.minutes:
            bits.append(f"exit={self.minutes}m")
        else:
            bits.append(f"target={self.target_r:g}R")
        return " ".join(bits)


#: Locked runs. CRT is the winner of the head-to-head; the ORB variants are the
#: honest alternatives it beat, kept so the comparison can be re-read.
SETUPS: dict[str, Setup] = {
    "crt": Setup("crt"),
    "crt_bias_struct": Setup("crt_bias_struct", "crt", "structure"),
    "crt_bias_ema": Setup("crt_bias_ema", "crt", "ema"),
}
for _variant, _stop, _target, _mins in (
    ("orb", "wick", 1.5, None),
    ("orb_mid", "mid", 1.5, None),
    ("orb_2r", "wick", 2.0, None),
    ("orb_90m", "wick", 1.5, 90),
):
    SETUPS[_variant] = Setup(_variant, "orb", "none", _stop, _target, _mins)
    for _bias in ("structure", "ema"):
        SETUPS[f"{_variant}_bias_{_bias}"] = Setup(
            f"{_variant}_bias_{_bias}", "orb", _bias, _stop, _target, _mins)


def session_bars(df: pd.DataFrame) -> pd.DataFrame:
    """Regular-session 5-minute bars only, New York time, oldest first."""
    d = df.copy()
    if d.index.tz is None:
        d.index = d.index.tz_localize("UTC")
    d.index = d.index.tz_convert(TZ)
    mins = d.index.hour * 60 + d.index.minute
    keep = (mins >= OPEN_ET[0] * 60 + OPEN_ET[1]) & (mins < SESSION_END[0] * 60)
    d = d.loc[keep].sort_index()
    return d[~d.index.duplicated(keep="first")]


def sessions(df: pd.DataFrame) -> list[tuple[object, pd.DataFrame]]:
    """One (date, bars) pair per trading day."""
    d = session_bars(df)
    return [(day, g) for day, g in d.groupby(d.index.date) if len(g) >= 12]


def _minutes(index: pd.DatetimeIndex) -> np.ndarray:
    return index.hour * 60 + index.minute


def opening_range(day: pd.DataFrame) -> tuple[pd.Series, pd.Series] | None:
    """C1 (09:30-10:00) and C2 (10:00-10:30) as OHLC rows, or None if short."""
    mins = _minutes(day.index)
    c1 = day[(mins >= 570) & (mins < 600)]
    c2 = day[(mins >= 600) & (mins < 630)]
    if len(c1) < 6 or len(c2) < 6:
        return None
    return _candle(c1), _candle(c2)


def _candle(bars: pd.DataFrame) -> pd.Series:
    return pd.Series({"open": float(bars["open"].iloc[0]),
                      "high": float(bars["high"].max()),
                      "low": float(bars["low"].min()),
                      "close": float(bars["close"].iloc[-1])})


def _completed(h1: pd.DataFrame, at: pd.Timestamp) -> pd.DataFrame:
    """Hourly bars that closed at or before `at` (bar start + 1h)."""
    if h1 is None or h1.empty:
        return h1.iloc[0:0] if h1 is not None else pd.DataFrame()
    h = h1.copy()
    if h.index.tz is None:
        h.index = h.index.tz_localize("UTC")
    h.index = h.index.tz_convert(TZ)
    h = h.sort_index()
    closes = h.index + pd.Timedelta(hours=1)
    return h.loc[closes <= at]


def structure_bias(h1: pd.DataFrame, at: pd.Timestamp, look: int = BIAS_LOOK) -> str:
    """'bull' | 'bear' | 'none' from higher highs and higher lows, or the reverse.

    Compares the recent half of the last `look` completed hourly bars with the
    older half: bull needs both a higher high and a higher low, bear the
    mirror. Anything else -- including a mixed reading -- is 'none', and a
    'none' reading is not traded.
    """
    done = _completed(h1, at)
    if len(done) < look:
        return "none"
    w = done.iloc[-look:]
    old, new = w.iloc[: look // 2], w.iloc[look // 2:]
    if new["high"].max() > old["high"].max() and new["low"].min() > old["low"].min():
        return "bull"
    if new["high"].max() < old["high"].max() and new["low"].min() < old["low"].min():
        return "bear"
    return "none"


def ema_bias(h1: pd.DataFrame, at: pd.Timestamp, n: int = BIAS_EMA_N) -> str:
    """'bull' when the last completed hourly close is above its EMA(n)."""
    done = _completed(h1, at)
    if len(done) < n:
        return "none"
    e = done["close"].ewm(span=n, adjust=False).mean().iloc[-1]
    c = float(done["close"].iloc[-1])
    if c > e:
        return "bull"
    if c < e:
        return "bear"
    return "none"


def bias_at(h1: pd.DataFrame, at: pd.Timestamp, kind: str) -> str:
    if kind == "none":
        return "any"
    if kind == "structure":
        return structure_bias(h1, at)
    if kind == "ema":
        return ema_bias(h1, at)
    raise ValueError(f"unknown bias reading {kind!r}")


def find_trade(day: pd.DataFrame, h1: pd.DataFrame, setup: Setup,
               fill: str = "next_open") -> dict | None:
    """The day's one trade for this setup, or None.

    `fill="next_open"` (default) fills the entry at the open of the bar after
    the signal close. `fill="close"` fills at the signal close itself and is
    only used to show how much that optimism is worth.
    """
    if setup.rule not in ("crt", "orb"):
        raise ValueError(f"unknown rule {setup.rule!r}")
    if fill not in ("next_open", "close"):
        raise ValueError(f"unknown fill {fill!r}")
    rng = opening_range(day)
    if rng is None:
        return None
    c1, c2 = rng
    mins = _minutes(day.index)
    after = day[(mins >= 630) & (mins <= ENTRY_CUTOFF[0] * 60 + ENTRY_CUTOFF[1])]
    if after.empty:
        return None

    signalled = _signal(day, after, c1, c2, setup)
    if signalled is None:
        return None
    side, sig_i, stop = signalled

    i = day.index.get_loc(after.index[sig_i]) if sig_i < len(after) else None
    if i is None:
        return None
    if fill == "next_open":
        if i + 1 >= len(day):
            return None
        entry_i, entry = i + 1, float(day["open"].iloc[i + 1])
    else:
        entry_i, entry = i, float(day["close"].iloc[i])

    if setup.bias != "none":
        want = "bull" if side == "long" else "bear"
        if bias_at(h1, day.index[entry_i], setup.bias) != want:
            return None

    risk = (entry - stop) if side == "long" else (stop - entry)
    if risk <= 0:
        return None
    target = entry + setup.target_r * risk if side == "long" else entry - setup.target_r * risk
    return _walk(day, entry_i, side, entry, stop, target, setup)


def _signal(day: pd.DataFrame, after: pd.DataFrame, c1: pd.Series, c2: pd.Series,
            setup: Setup) -> tuple[str, int, float] | None:
    """(side, position of the signal bar inside `after`, stop price)."""
    highs = after["high"].to_numpy(float)
    lows = after["low"].to_numpy(float)
    closes = after["close"].to_numpy(float)

    if setup.rule == "orb":
        for k in range(len(after)):
            if closes[k] > c1["high"]:
                return "long", k, float(after["low"].iloc[k]) if setup.stop == "wick" \
                    else float((c1["high"] + c1["low"]) / 2.0)
            if closes[k] < c1["low"]:
                return "short", k, float(after["high"].iloc[k]) if setup.stop == "wick" \
                    else float((c1["high"] + c1["low"]) / 2.0)
        return None

    # CRT: the first sweep of a C1 side that closes back inside arms the setup;
    # the trade is the first later close beyond C2's opposite extreme.
    armed: str | None = None
    for k in range(len(after)):
        if armed == "long" and closes[k] > c2["high"]:
            return "long", k, float(c2["low"])
        if armed == "short" and closes[k] < c2["low"]:
            return "short", k, float(c2["high"])
        if armed is None:
            if lows[k] < c1["low"] and closes[k] > c1["low"]:
                armed = "long"
            elif highs[k] > c1["high"] and closes[k] < c1["high"]:
                armed = "short"
    return None


def _walk(day: pd.DataFrame, entry_i: int, side: str, entry: float, stop: float,
          target: float, setup: Setup) -> dict:
    """Resolve the trade on the bars after entry.

    A bar that touches both the stop and the target is booked as the stop: the
    pessimistic reading, because a 5-minute bar cannot say which came first.
    """
    last_i = len(day) - 1
    exit_i, exit_px, reason = last_i, float(day["close"].iloc[last_i]), "close"
    deadline = None
    if setup.minutes:
        deadline = day.index[entry_i] + pd.Timedelta(minutes=setup.minutes)

    for j in range(entry_i + 1, len(day)):
        if deadline is not None and day.index[j] >= deadline:
            exit_i, exit_px, reason = j, float(day["open"].iloc[j]), "time"
            break
        hi, lo = float(day["high"].iloc[j]), float(day["low"].iloc[j])
        if side == "long":
            if lo <= stop:
                exit_i, exit_px, reason = j, stop, "stop"
                break
            if hi >= target:
                exit_i, exit_px, reason = j, target, "target"
                break
        else:
            if hi >= stop:
                exit_i, exit_px, reason = j, stop, "stop"
                break
            if lo <= target:
                exit_i, exit_px, reason = j, target, "target"
                break

    direction = 1.0 if side == "long" else -1.0
    risk = abs(entry - stop)
    gross_bps = direction * (exit_px - entry) / entry * 10_000.0
    return {
        "side": side,
        "entry_at": day.index[entry_i],
        "entry": entry,
        "stop": stop,
        "target": target,
        "exit_at": day.index[exit_i],
        "exit": exit_px,
        "reason": reason,
        "risk": risk,
        "gross_bps": gross_bps,
        "r": direction * (exit_px - entry) / risk if risk else 0.0,
        "held_min": int((day.index[exit_i] - day.index[entry_i]).total_seconds() // 60),
    }
