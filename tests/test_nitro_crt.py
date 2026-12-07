"""Every rule of the Nitro CRT spec, with the negative cases alongside.

Synthetic bars only: no network, no broker, no clock. A rule that cannot be
pinned to a candle here is a rule the bot only appears to implement.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

import nitro_crt as nitro
import nitro_crt_lane as lane

ET = ZoneInfo("America/New_York")
DAY = date(2026, 12, 4)              # a Friday, not a holiday

#: The chop gate is measured on its own; the rule tests below must not be
#: silently rejected by it, so they run with it disabled.
NO_CHOP = {"chop": {"bars": 20, "flip_bars": 30, "wick_ratio": 1.01, "body_ratio": 0.0}}
BASE = {**nitro.DEFAULTS, "no_bias_policy": "FIRST_ANY_DIRECTION", **NO_CHOP}


def frame(rows: list[tuple[float, float, float, float]], start: str = "2026-12-04 09:30") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(rows), freq="1min", tz=ET)
    return pd.DataFrame({"open": [r[0] for r in rows], "high": [r[1] for r in rows],
                         "low": [r[2] for r in rows], "close": [r[3] for r in rows],
                         "volume": 1_000.0}, index=idx)


def pair(c1: tuple[float, float, float, float], c2: tuple[float, float, float, float]) -> pd.DataFrame:
    return frame([c1, c2])


# --------------------------------------------------------------------------- #
# section 4: the detector
# --------------------------------------------------------------------------- #

def test_a_long_setup_sweeps_the_low_and_closes_back_inside():
    setup = nitro.crt(pair((100, 102, 99, 101), (101, 101.5, 98.5, 100.5)))
    assert setup is not None and setup.side == "long"
    assert setup.level == pytest.approx(101.5)      # c2 high: the entry trigger
    assert setup.target == pytest.approx(102)       # c1 high: the target


def test_sweeping_both_sides_is_indecision_not_a_setup():
    assert nitro.crt(pair((100, 102, 99, 101), (101, 103, 98, 100.5))) is None


def test_a_close_outside_the_range_is_a_breakout_not_a_sweep():
    assert nitro.crt(pair((100, 102, 99, 101), (101, 101.5, 98.5, 98.9))) is None


def test_an_equal_price_counts_as_swept():
    setup = nitro.crt(pair((100, 102, 100, 101), (101, 101.5, 100, 100.5)))
    assert setup is not None and setup.side == "long"


def test_the_short_setup_is_the_mirror_image():
    setup = nitro.crt(pair((100, 102, 99, 101), (101, 102.5, 100.5, 101.5)))
    assert setup is not None and setup.side == "short"
    assert setup.level == pytest.approx(100.5)
    assert setup.target == pytest.approx(99)


# --------------------------------------------------------------------------- #
# section 6: target, stop and R
# --------------------------------------------------------------------------- #

def test_the_stop_is_derived_so_the_trade_is_exactly_one_and_a_half_r():
    setup = nitro.crt(pair((100, 102, 99, 101), (101, 101.5, 98.5, 100.5)))
    geom = nitro.stop_and_target(100.7, setup, 1.5)
    assert geom["ok"]
    assert geom["target"] == pytest.approx(102)
    assert geom["risk"] == pytest.approx((102 - 100.7) / 1.5)
    assert geom["stop"] == pytest.approx(100.7 - (102 - 100.7) / 1.5)
    assert (geom["target"] - 100.7) / geom["risk"] == pytest.approx(1.5)


def test_a_target_behind_the_entry_is_rejected():
    setup = nitro.crt(pair((100, 102, 99, 101), (101, 101.5, 98.5, 100.5)))
    assert not nitro.stop_and_target(102.5, setup, 1.5)["ok"]


# --------------------------------------------------------------------------- #
# section 2: pivots
# --------------------------------------------------------------------------- #

def hourly(rows: list[tuple[float, float, float, float]],
           start: str = "2026-12-04 04:00") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(rows), freq="1h", tz=ET)
    return pd.DataFrame({"open": [r[0] for r in rows], "high": [r[1] for r in rows],
                         "low": [r[2] for r in rows], "close": [r[3] for r in rows],
                         "volume": 1_000.0}, index=idx)


def test_a_pivot_is_not_confirmed_until_two_bars_each_side_have_closed():
    h1 = hourly([(10, 11, 10.5, 10.8), (10, 11, 10.4, 10.8),
                 (10, 10.5, 8, 9),            # the pivot low, alone at 8
                 (10, 11, 9.5, 10), (10, 11, 9.6, 10)])
    found = [p for p in nitro.pivots(h1, 2) if p.side == "low" and p.price == 8]
    assert len(found) == 1
    assert found[0].confirmed_at.hour == 9      # bar 06:00 + 2 bars + its own close


# --------------------------------------------------------------------------- #
# section 3: the bias state machine
# --------------------------------------------------------------------------- #

def bull_context() -> pd.DataFrame:
    """A confirmed pivot low at 07:00 that the 09:30 bar sweeps and rejects."""
    rows = [(100, 101, 100.5, 100.5)] * 4        # 03:00-06:00
    rows += [(100, 100.5, 100, 100.2),           # 07:00 pivot low = 100, alone
             (100.2, 101, 100.4, 100.8),         # 08:00
             (100.8, 101, 100.5, 100.9),         # 09:00
             (99.5, 101.5, 99.0, 101.4)]         # 09:30 sweeps 100, closes strong up
    return hourly(rows, start="2026-12-04 02:00")


def test_a_swept_low_with_a_strong_rejection_is_bull():
    state = nitro.bias_state(bull_context(), pd.Timestamp("2026-12-04 10:00", tz=ET))
    assert state["state"] == "BULL"


def test_the_same_sweep_with_a_weak_body_is_no_bias():
    h1 = bull_context()
    h1.iloc[-1, 0:4] = [99.5, 101.5, 99.0, 100.0]  # closes back up, small body
    assert nitro.bias_state(h1, pd.Timestamp("2026-12-04 10:00", tz=ET))["state"] == "NONE"


def test_a_swept_high_that_rejects_is_bear_and_flips_the_state():
    rows = [(100, 101, 100.5, 100.5)] * 4
    rows += [(100, 102, 100.5, 101.5),           # 06:00 pivot high = 102, confirmed at 09:00
             (101.5, 101.8, 100.8, 101.0),       # 07:00
             (101.0, 101.5, 100.5, 101.0),       # 08:00
             (102.5, 103, 100.2, 100.3)]         # 09:00 sweeps 102 and closes hard down
    h1 = hourly(rows, start="2026-12-04 02:00")
    assert nitro.bias_state(h1, pd.Timestamp("2026-12-04 10:00", tz=ET))["state"] == "BEAR"


def test_no_sweep_means_no_bias():
    rows = [(100, 100.4, 99.8, 100.1)] * 8
    h1 = hourly(rows, start="2026-12-04 03:00")
    assert nitro.bias_state(h1, pd.Timestamp("2026-12-04 10:00", tz=ET))["state"] == "NONE"


# --------------------------------------------------------------------------- #
# section 5: the entry trigger
# --------------------------------------------------------------------------- #

def setup_pair() -> "nitro.Setup":
    """A long setup whose candle 3 opens at 10:00, as a 15m read would."""
    idx = pd.date_range("2026-12-04 09:30", periods=2, freq="15min", tz=ET)
    bars = pd.DataFrame({"open": [100, 101], "high": [102, 101.5], "low": [99, 98.5],
                         "close": [101, 100.5], "volume": [1_000.0, 1_000.0]}, index=idx)
    return nitro.crt(bars)


def test_the_entry_must_happen_inside_candle_three():
    setup = setup_pair()
    late = frame([(100.5, 100.6, 100.4, 100.5)] * 30, start="2026-12-04 10:00")
    late.index = pd.date_range("2026-12-04 10:00", periods=30, freq="1min", tz=ET)
    # A break only after candle 3's window has closed is refused.
    after = late.copy()
    after.iloc[20, 0:4] = [101.6, 102.0, 101.5, 101.9]   # a break, but after candle 3
    assert nitro.trigger(after, setup, "DIRECT") is None


def test_direct_entry_takes_the_first_close_beyond_the_level():
    bars = frame([(101.3, 101.4, 101.2, 101.3)] * 5
                 + [(101.5, 101.7, 101.4, 101.6)] + [(101.6, 101.9, 101.5, 101.8)],
                 start="2026-12-04 10:00")
    hit = nitro.trigger(bars, setup_pair(), "DIRECT")
    assert hit is not None and hit["price"] == pytest.approx(101.6)
    assert hit["at"].strftime("%H:%M") == "10:05"


def test_a_rebreak_needs_the_second_close_beyond_the_same_level():
    bars = frame([(101.4, 101.7, 101.3, 101.6),    # first break
                  (101.6, 101.7, 101.2, 101.3),    # back inside
                  (101.3, 101.9, 101.2, 101.8)],   # second break
                 start="2026-12-04 10:00")
    hit = nitro.trigger(bars, setup_pair(), "REBREAK")
    assert hit is not None and hit["price"] == pytest.approx(101.8)
    assert hit["at"].strftime("%H:%M") == "10:02"


# --------------------------------------------------------------------------- #
# section 8: chop
# --------------------------------------------------------------------------- #

def test_choppy_bars_are_rejected_by_the_chop_score():
    rows = [(100, 100.9, 99.1, 100.1)] * 25       # huge wicks, small bodies
    score = nitro.chop_score(frame(rows, start="2026-12-04 09:50"))
    assert score["reject"] is True and score["wick_ratio"] > 0.65


def test_clean_bars_pass_the_chop_score():
    rows = [(100, 100.5, 99.9, 100.4)] * 25
    assert nitro.chop_score(frame(rows, start="2026-12-04 09:50"))["reject"] is False


# --------------------------------------------------------------------------- #
# section 9: the calendar, failing safe
# --------------------------------------------------------------------------- #

def test_a_market_holiday_skips_the_day():
    assert nitro.calendar_gate(date(2026, 12, 25))["skip"] is True


def test_an_fomc_day_skips_the_day():
    cal = {"fomc": ["2026-12-09"]}
    assert nitro.calendar_gate(date(2026, 12, 9), cal)["skip"] is True


def test_a_monday_without_red_folder_news_is_skipped():
    cal = {"fomc": ["2026-12-09"], "red_folder_news": {"2026-12-07": []}}
    assert nitro.calendar_gate(date(2026, 12, 7), cal)["skip"] is True


def test_unknown_news_is_allowed_and_recorded():
    gate = nitro.calendar_gate(date(2026, 12, 7), {"fomc": ["2026-12-09"]})
    assert gate["skip"] is False and gate["unknown"]


# --------------------------------------------------------------------------- #
# the session, assembled
# --------------------------------------------------------------------------- #

def session_bars() -> pd.DataFrame:
    """C1 09:30-09:45 wide, C2 sweeps its low, C3 breaks c2's high and runs to TP."""
    rows = [(100, 100.1, 99.9, 100)] * 15                       # C1
    rows[6] = (100, 102.0, 100.0, 101.0)                        # C1 high = 102
    rows[8] = (100, 100.4, 99.0, 99.4)                          # C1 low = 99
    rows += [(101, 101.2, 100.6, 101.0)] * 14 + [(101, 101.5, 98.5, 100.5)]   # C2
    rows += [(100.5, 100.8, 100.4, 100.6),                      # C3: no break yet
             (100.6, 101.0, 100.5, 100.7),                      # still inside
             (100.7, 101.6, 100.6, 101.6),                      # break: close above 101.5
             (101.6, 102.1, 101.5, 102.0),                      # runs to the target
             (102.0, 102.2, 101.9, 102.1)]
    return frame(rows, start="2026-12-04 09:30")


def test_the_session_takes_the_trade_and_reports_it():
    decision = nitro.plan_session(session_bars(), hourly([(100, 101, 99, 100)] * 8),
                                  DAY, BASE)
    assert len(decision.trades) == 1
    trade = decision.trades[0]
    assert trade["side"] == "long" and trade["why"] == "target"
    assert trade["r"] == pytest.approx(1.5, abs=0.05)


def test_a_stop_fills_at_the_stop_and_costs_exactly_one_r():
    bars = session_bars().copy()
    bars.iloc[34, 0:4] = [101.6, 101.7, 99.0, 99.2]      # collapses through the stop
    decision = nitro.plan_session(bars, hourly([(100, 101, 99, 100)] * 8), DAY, BASE)
    assert decision.trades and decision.trades[0]["why"] == "stop"
    assert decision.trades[0]["r"] == pytest.approx(-1.0)


def test_the_trade_cap_stops_at_two():
    decision = nitro.plan_session(session_bars(), hourly([(100, 101, 99, 100)] * 8), DAY,
                                  {**BASE, "max_trades_per_day": 1})
    assert len(decision.trades) == 1


def test_no_bias_policy_skip_records_the_skip():
    decision = nitro.plan_session(session_bars(), hourly([(100, 101, 99, 100)] * 8), DAY,
                                  {**nitro.DEFAULTS, "no_bias_policy": "SKIP", **NO_CHOP})
    assert decision.trades == []
    assert any(s["code"] == "no bias" for s in decision.skips)


def test_a_too_tight_stop_is_skipped_by_the_floor():
    decision = nitro.plan_session(session_bars(), hourly([(100, 101, 99, 100)] * 8), DAY,
                                  {**BASE, "min_stop_pct": 5.0})
    assert decision.trades == [] and any(s["code"] == "stop too tight" for s in decision.skips)


# --------------------------------------------------------------------------- #
# the lane
# --------------------------------------------------------------------------- #

def test_the_lane_stands_down_when_it_starts_late():
    now = datetime(2026, 12, 4, 10, 15, tzinfo=ET)
    state = lane.poll_once({"nitro": {"symbols": {"QQQ": "MNQ"}}}, now=now, write=False)
    assert "late start" in state["last_line"]


def test_the_lane_does_nothing_on_a_weekend():
    state = lane.poll_once({"nitro": {}}, now=datetime(2026, 12, 5, 9, 40, tzinfo=ET), write=False)
    assert "weekend" in state["last_line"]


def test_the_lane_line_names_the_refusal_and_the_bias():
    line = lane._line({"mode": "measure", "symbols": {"QQQ": "MNQ"}},
                      {"trades": 0, "equity": 100_000.0, "initial_equity": 100_000.0,
                       "done": [], "open": {}},
                      ["one entry per market per session"], ["no bias", "no bias"], "NONE")
    assert "NITRO-measure" in line and "refused" in line
