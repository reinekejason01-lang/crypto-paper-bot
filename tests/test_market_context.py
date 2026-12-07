"""The market-context layer: every read pinned, and its limits pinned harder.

The most important tests here are not the classification ones. They are the
ones that prove the layer cannot do the wrong thing: it cannot increase size,
it cannot invent a trade, and it cannot reach a broker. A discretionary layer
that quietly widens risk is worse than no layer at all.
"""

from __future__ import annotations

from datetime import date
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

import market_context as mc

ET = ZoneInfo("America/New_York")
DAY = date(2026, 12, 4)


def bars(rows, start="2026-12-04 09:30", freq="5min") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(rows), freq=freq, tz=ET)
    return pd.DataFrame({"open": [r[0] for r in rows], "high": [r[1] for r in rows],
                         "low": [r[2] for r in rows], "close": [r[3] for r in rows],
                         "volume": [1_000.0] * len(rows)}, index=idx)


def trending(n=24, step=0.5, start=100.0) -> pd.DataFrame:
    rows = []
    price = start
    for _ in range(n):
        rows.append((price, price + step * 0.6, price - step * 0.2, price + step))
        price += step
    return bars(rows)


def chopping(n=60, amp=0.4, start=100.0) -> pd.DataFrame:
    """A 1-minute session that goes up, back, down, back: no net move at all."""
    cycle = [start, start + amp, start, start - amp]
    rows = [(cycle[i % 4], cycle[i % 4] + 0.05, cycle[i % 4] - 0.05, cycle[i % 4])
            for i in range(n)]
    return bars(rows, freq="1min")


def newsy(n=24, start=100.0) -> pd.DataFrame:
    rows = [(start, start + 0.1, start - 0.1, start) for _ in range(n)]
    rows[6] = (start, start + 4.0, start - 0.2, start + 3.8)     # an impulse
    rows[15] = (start + 3.8, start + 5.0, start + 3.6, start + 4.9)
    return bars(rows)


# --------------------------------------------------------------------------- #
# the read: opening drive
# --------------------------------------------------------------------------- #

def test_a_clean_drive_has_high_efficiency_and_few_flips():
    drive = mc.opening_drive(trending(), 30)
    assert drive["ok"] and drive["efficiency"] >= 0.35
    assert drive["flips"] <= 2 and drive["direction"] == "up"


def test_a_two_sided_open_is_an_unclean_drive():
    drive = mc.opening_drive(chopping(), 30)
    assert drive["ok"] and drive["efficiency"] < 0.2


def test_a_drive_needs_bars():
    one = bars([(100, 100.1, 99.9, 100)])
    assert mc.opening_drive(one, 30)["ok"] is False


# --------------------------------------------------------------------------- #
# the read: levels
# --------------------------------------------------------------------------- #

def test_prior_day_levels_come_from_the_previous_session_only():
    m5 = pd.concat([bars([(100, 105, 95, 102)], start="2026-12-03 09:30", freq="1D"),
                    bars([(102, 103, 101, 102.5)], start="2026-12-04 09:30", freq="1D")])
    prev = mc.prior_day_levels(m5, DAY)
    assert prev["high"] == 105 and prev["low"] == 95 and prev["close"] == 102


def test_overnight_range_reads_the_bars_before_the_open():
    m5 = pd.concat([bars([(100, 101, 99.5, 100.5)], start="2026-12-04 08:00"),
                    bars([(100.5, 102, 100, 101)], start="2026-12-04 09:30")])
    on = mc.overnight_range(m5, DAY)
    assert on["bars"] == 1 and on["high"] == 101 and on["low"] == 99.5


def test_no_premarket_bars_means_no_invented_on_level():
    on = mc.overnight_range(bars([(100, 101, 99, 100)]), DAY)
    assert on["high"] is None and on["bars"] == 0


def test_level_distance_is_in_daily_range_units():
    d = mc.level_distance(100.0, {"prior_high": 110.0, "prior_low": 90.0,
                                  "on_high": 101.5, "on_low": None}, unit=20.0)
    assert d["prior_high"] == pytest.approx(0.5)
    assert d["prior_low"] == pytest.approx(0.5)
    assert d["on_high"] == pytest.approx(0.075)
    assert d["nearest"] == pytest.approx(0.075)


def test_a_zero_unit_never_divides_by_zero():
    d = mc.level_distance(100.0, {"prior_high": 110.0}, unit=0.0)
    assert d["prior_high"] is None and d["nearest"] is None


# --------------------------------------------------------------------------- #
# the read: spread and volatility
# --------------------------------------------------------------------------- #

def test_a_spread_at_twice_its_median_is_wide():
    st = mc.spread_vol_state(6.0, 3.0, 1.0, 1.0)
    assert st["spread_wide"] and not st["spread_blowout"]


def test_a_spread_four_times_its_median_is_a_blowout():
    st = mc.spread_vol_state(12.0, 3.0, 1.0, 1.0)
    assert st["spread_blowout"] is True


def test_thin_travel_is_flagged_against_the_same_time_median():
    st = mc.spread_vol_state(3.0, 3.0, 0.4, 1.0)
    assert st["vol_thin"] is True and st["vol_ratio"] == pytest.approx(0.4)


def test_missing_spread_never_raises_and_never_flags():
    st = mc.spread_vol_state(None, None, None, None)
    assert st == {"spread_ratio": None, "spread_wide": False,
                  "spread_blowout": False, "vol_ratio": None, "vol_thin": False}


# --------------------------------------------------------------------------- #
# the read: regime
# --------------------------------------------------------------------------- #

def test_a_straight_session_is_a_trend_day():
    s = trending()
    assert mc.regime(mc.opening_drive(s, 30), s)["name"] == "trend_day"


def test_a_two_sided_session_is_range_chop():
    s = chopping()
    assert mc.regime(mc.opening_drive(s, 30), s)["name"] == "range_chop"


def test_two_impulse_bars_make_it_news_driven():
    s = newsy()
    r = mc.regime(mc.opening_drive(s, 30), s)
    assert r["name"] == "news_driven" and len(r["markers"]) >= 2


def test_one_impulse_bar_is_not_enough_to_call_news():
    rows = [(100, 100.1, 99.9, 100) for _ in range(24)]
    rows[6] = (100, 104, 99.9, 103.8)
    s = bars(rows)
    assert mc.regime(mc.opening_drive(s, 30), s)["name"] != "news_driven"


def test_no_bars_is_unknown_not_a_guess():
    assert mc.regime({}, bars([(100, 100, 100, 100)]))["name"] == "unknown"


# --------------------------------------------------------------------------- #
# the verdict: monotone, bounded, and honest about why
# --------------------------------------------------------------------------- #

def test_a_clean_trend_day_is_left_alone():
    ctx = mc.assess(DAY, trending(), spread_bps=3.0, spread_median=3.0,
                    travel_median=1.0)
    assert ctx.action == "allow" and ctx.scale == 1.0


def test_range_chop_halves_the_size_and_says_why():
    ctx = mc.assess(DAY, chopping(), spread_bps=3.0, spread_median=3.0,
                    travel_median=1.0)
    assert ctx.action == "downsize" and ctx.scale == pytest.approx(0.5)
    assert any("range-chop" in w for w in ctx.why)


def test_a_spread_blowout_skips_and_names_the_number():
    ctx = mc.assess(DAY, trending(), spread_bps=20.0, spread_median=3.0,
                    travel_median=1.0)
    assert ctx.action == "skip" and ctx.scale == 0.0
    assert any("spread" in w for w in ctx.why)


def test_scale_never_leaves_the_unit_interval():
    for frame in (trending(), chopping(), newsy()):
        for spread in (0.5, 3.0, 6.0, 30.0):
            ctx = mc.assess(DAY, frame, spread_bps=spread, spread_median=3.0,
                            travel_median=1.0)
            assert 0.0 <= ctx.scale <= 1.0, (frame.shape, spread, ctx.scale)


def test_repeated_downsize_rules_floors_at_min_scale_not_below():
    """Chop + thin travel + wide spread together must not reach zero silently."""
    ctx = mc.assess(DAY, chopping(), spread_bps=6.0, spread_median=3.0,
                    travel_median=100.0)
    assert ctx.action == "downsize"
    assert ctx.scale >= mc.DEFAULTS["min_scale"]


def test_no_bars_skips_rather_than_guessing():
    ctx = mc.assess(date(2026, 12, 7), trending())     # no bars for that day
    assert ctx.action == "skip" and "no bars" in ctx.why[0]


def test_a_news_session_downsizes_rather_than_skipping_by_default():
    ctx = mc.assess(DAY, newsy(), spread_bps=3.0, spread_median=3.0,
                    travel_median=1.0)
    assert ctx.action == "downsize" and ctx.scale < 1.0


def test_skip_on_news_can_be_switched_on_and_is_then_explicit():
    ctx = mc.assess(DAY, newsy(), {"skip": {"news_breakout": True}},
                    spread_bps=3.0, spread_median=3.0, travel_median=1.0)
    assert ctx.action == "skip" and ctx.why


def test_the_drive_is_measured_from_the_regular_open_not_the_premarket():
    """A 04:00 pre-market impulse must not become the 09:30 opening drive."""
    pre = bars([(100, 130, 99, 128)], start="2026-12-04 04:00")
    sess = bars([(100, 100.6, 99.8, 100.5), (100.5, 101.1, 100.3, 101.0),
                 (101.0, 101.6, 100.8, 101.5)], start="2026-12-04 09:30")
    ctx = mc.assess(DAY, pd.concat([pre, sess]), spread_bps=3.0,
                    spread_median=3.0, travel_median=1.0)
    assert ctx.regime["name"] == "trend_day"
    assert ctx.drive["range"] < 2.0, "a 30-point pre-market bar would blow this up"


def test_a_pre_open_snapshot_skips_instead_of_reading_the_premarket():
    pre = bars([(100, 130, 99, 128)], start="2026-12-04 04:00")
    ctx = mc.assess(DAY, pre, spread_bps=3.0, spread_median=3.0, travel_median=1.0)
    assert ctx.action == "skip" and "not opened" in ctx.why[0]


# --------------------------------------------------------------------------- #
# the containment tests -- the reason this module is safe
# --------------------------------------------------------------------------- #

def test_the_layer_cannot_reach_a_broker():
    import ast
    import inspect
    src = inspect.getsource(mc)
    tree = ast.parse(src)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not (imported & {"bot", "execution", "guard", "requests", "urllib"}), imported


def test_the_layer_exposes_no_order_or_sizing_entry_point():
    public = [n for n in dir(mc) if not n.startswith("_")]
    banned = ("order", "submit", "place", "execute", "buy", "sell", "size_position")
    assert not [n for n in public if any(b in n.lower() for b in banned)], public


def test_shadow_never_returns_more_trades_than_the_rules_gave():
    trades = [{"setup": "a", "side": "long", "r": 1.5, "risk": 2.0},
              {"setup": "b", "side": "short", "r": -1.0, "risk": 2.0}]
    for frame in (trending(), chopping(), newsy()):
        ctx = mc.assess(DAY, frame, spread_bps=3.0, spread_median=3.0,
                        travel_median=1.0)
        would = mc.apply_scale(trades, ctx)
        assert len(would) <= len(trades)
        notes = mc.shadow_of(trades, ctx)
        assert len(notes) == len(trades)


def test_a_skip_produces_no_trades_and_notes_that_say_so():
    trades = [{"setup": "a", "side": "long", "r": 1.5, "risk": 2.0}]
    ctx = mc.assess(DAY, trending(), spread_bps=99.0, spread_median=3.0,
                    travel_median=1.0)
    assert mc.apply_scale(trades, ctx) == []
    assert mc.shadow_of(trades, ctx)[0]["would"] == "skip"


def test_scaling_cuts_the_r_of_a_trade_and_never_raises_it():
    trades = [{"setup": "a", "side": "long", "r": 1.5, "risk": 2.0}]
    ctx = mc.assess(DAY, chopping(), spread_bps=3.0, spread_median=3.0,
                    travel_median=1.0)
    scaled = mc.apply_scale(trades, ctx)[0]
    assert scaled["r"] < 1.5 and scaled["r"] == pytest.approx(0.75)


def test_shadow_does_not_mutate_the_trades_it_is_shown():
    trades = [{"setup": "a", "side": "long", "r": 1.5, "risk": 2.0}]
    before = [dict(t) for t in trades]
    ctx = mc.assess(DAY, chopping(), spread_bps=3.0, spread_median=3.0,
                    travel_median=1.0)
    mc.shadow_of(trades, ctx)
    mc.apply_scale(trades, ctx)
    assert trades == before


def test_default_mode_is_shadow():
    assert mc.DEFAULTS["mode"] == "shadow"
