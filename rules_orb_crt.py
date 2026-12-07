"""Two plug-in rule modules: opening-range breakout (ORB) and candle-range
theory (CRT).

Both are DISABLED by default via `engine.strategies` in config.json. Neither has
been measured out of sample, so enabling one is a research decision and no edge
is claimed for either. They exist to prove the execution engine can carry a
strategy other than the one it shipped with, and to give the locked ORB-vs-CRT
head-to-head somewhere to land.

Each follows the same contract as every strategy in bot.py: take OHLCV bars, add
a causal `want_long` column (1 = hold long, 0 = flat) plus `atr` and `stop_atr`.
No look-ahead: bar i uses bars <= i only.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

#: Placeholder edge assumptions, in basis points per trade. Unmeasured -- replace
#: them with the head-to-head result before enabling either rule.
RULE_EDGE_BPS = {"orb": 120.0, "crt": 90.0}


def _prep(df: pd.DataFrame, atr_n: int) -> pd.DataFrame:
    # Imported here: bot.py imports this module lazily from apply_strategy, so a
    # module-level import would be circular.
    import bot

    d = df.copy()
    d["atr"] = bot.atr(df, atr_n)
    d["want_long"] = 0
    return d


def _session_starts(index: pd.DatetimeIndex) -> list[int]:
    """Index positions where a new UTC day begins."""
    stamps = index.tz_convert("UTC").date if index.tz is not None else index.date
    return [i for i in range(len(stamps)) if i == 0 or stamps[i] != stamps[i - 1]]


def orb(df: pd.DataFrame, p: dict) -> pd.DataFrame:
    """Opening-range breakout, long only.

    The opening range is the first `range_bars` bars of each UTC day. After it
    has formed, a close above the range high is the entry; the position is
    flattened when the day rolls over. Spot only, so a break below the range is
    not traded.

    On daily bars every day is one bar, so the range never forms after it and
    this rule never signals. That is honest: ORB needs intraday bars.
    """
    d = _prep(df, int(p.get("atr_n", 14)))
    range_bars = max(1, int(p.get("range_bars", 4)))
    d["stop_atr"] = float(p.get("stop_atr", 1.0))

    high, low, close = (d[c].to_numpy(float) for c in ("high", "low", "close"))
    want = np.zeros(len(d), dtype=int)
    starts = set(_session_starts(d.index))
    in_pos = 0
    hi = lo = np.nan
    formed = 0

    for i in range(len(d)):
        if i in starts:
            hi, lo, formed, in_pos = np.nan, np.nan, 0, 0
        if formed < range_bars:
            hi = high[i] if not np.isfinite(hi) else max(hi, high[i])
            lo = low[i] if not np.isfinite(lo) else min(lo, low[i])
            formed += 1
            want[i] = 0
            continue
        if not (np.isfinite(hi) and np.isfinite(lo)):
            want[i] = 0
            continue
        if in_pos:
            want[i] = 1
        elif close[i] > hi:
            in_pos = 1
            want[i] = 1
        else:
            want[i] = 0
    d["want_long"] = want
    return d


def crt(df: pd.DataFrame, p: dict) -> pd.DataFrame:
    """Candle-range theory, long only, three candles.

    1. The range candle sets a high and a low.
    2. The sweep candle takes out the low and closes back inside the range.
    3. The confirmation candle closes above the range high.

    Enter on that confirmation close (acted on at the next bar's open, like every
    other strategy here), hold until price closes below the sweep low or the time
    stop expires.
    """
    d = _prep(df, int(p.get("atr_n", 14)))
    time_stop = int(p.get("time_stop", 10))
    d["stop_atr"] = float(p.get("stop_atr", 1.5))

    high, low, close = (d[c].to_numpy(float) for c in ("high", "low", "close"))
    want = np.zeros(len(d), dtype=int)
    in_pos, held, invalidation = 0, 0, np.nan

    for i in range(len(d)):
        if in_pos:
            held += 1
            if (np.isfinite(invalidation) and close[i] < invalidation) or held >= time_stop:
                in_pos, held = 0, 0
            want[i] = in_pos
            continue
        if i < 3:
            continue
        range_hi, range_lo = high[i - 2], low[i - 2]
        swept = low[i - 1] < range_lo and close[i - 1] > range_lo
        confirmed = close[i] > range_hi
        if swept and confirmed:
            in_pos, held, invalidation = 1, 0, low[i - 1]
        want[i] = in_pos
    d["want_long"] = want
    return d


RULES = {"orb": orb, "crt": crt}
