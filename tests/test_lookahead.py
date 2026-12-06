"""No look-ahead.

The bot's convention is: a signal decided from the close of bar t is acted on
at the NEXT bar's open. So the honest invariant is that the signal at bar t may
use bars <= t and must not change when anything after t changes. That is what
these tests prove, for every registered strategy.

(Truncating the frame at t and comparing the decision at t is the strongest
formulation: if the signal peeked forward it would differ from the full-frame
value, because the future bars simply are not there.)
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import bot

CASES = [
    ("trend_ema", {"fast": 12, "slow": 26, "trend_n": 200}),
    ("range_mr", {"lookback": 48, "z_entry": 1.8, "adx_max": 25.0}),
    ("donchian_vol", {"entry_n": 30, "exit_n": 10}),
    ("pullback_ema", {"fast": 21, "slow": 55, "trend_n": 200, "touch": 3, "time_stop": 24}),
    ("rsi2_trend", {"rsi_entry": 10, "exit_rsi": 60, "trend_n": 200, "time_stop": 6}),
    ("squeeze_breakout", {"look": 20, "exit_look": 10, "pct": 30, "time_stop": 48}),
]


def _wobbly(n=520):
    """A series with trends, dips and ranges so every strategy actually fires."""
    rng = np.random.default_rng(11)
    steps = 0.002 + 0.03 * np.sin(np.arange(n) / 9.0) + rng.normal(0, 0.012, n)
    close = 100.0 * np.cumprod(1.0 + steps)
    open_ = np.concatenate([[100.0], close[:-1]])
    idx = pd.date_range(end=bot._now().replace(hour=0, minute=0, second=0, microsecond=0),
                        periods=n, freq="1D", tz="UTC")
    return pd.DataFrame({"open": open_, "high": np.maximum(open_, close) * 1.01,
                         "low": np.minimum(open_, close) * 0.99, "close": close,
                         "volume": np.full(n, 1000.0)}, index=idx)


@pytest.mark.parametrize("name,params", CASES)
def test_truncating_the_future_does_not_change_the_signal(name, params):
    df = _wobbly()
    full = bot.apply_strategy(name, df, params)["want_long"]

    for t in (300, 400, 450, len(df) - 1):
        part = bot.apply_strategy(name, df.iloc[: t + 1], params)["want_long"]
        assert part.iloc[t] == full.iloc[t], (
            f"{name}: signal at bar {t} changed when future bars were removed "
            f"(part={part.iloc[t]}, full={full.iloc[t]}) -- that is look-ahead"
        )


@pytest.mark.parametrize("name,params", CASES)
def test_mutating_bars_after_t_does_not_change_signal_at_t(name, params):
    df = _wobbly()
    t = len(df) - 2
    base = bot.apply_strategy(name, df, params)["want_long"].iloc[t]

    for col in ("open", "high", "low", "close"):
        mutated = df.copy()
        mutated.iloc[t + 1:, mutated.columns.get_loc(col)] *= 3.0
        got = bot.apply_strategy(name, mutated, params)["want_long"].iloc[t]
        assert got == base, f"{name}: mutating {col} after bar {t} changed the signal at {t}"


def test_forming_bar_is_dropped():
    idx = pd.date_range(end=bot._now(), periods=10, freq="1D", tz="UTC")
    df = pd.DataFrame({"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0,
                       "volume": 1.0}, index=idx)
    out = bot.drop_forming_bar(df, "1Day")
    assert len(out) == len(df) - 1
    assert out.index[-1] < bot._now()
