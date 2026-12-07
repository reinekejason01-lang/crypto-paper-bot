"""The locked ETF rules: bias filter, session rules, and the paper lane.

Every test builds its own bars. Nothing here touches the network or the Alpaca
account, and the lane's clock is passed in, so a "day" is a fact in the test
rather than whatever time the CI machine happens to be at.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

import execution
import orb_crt_lane as lane
import orb_crt_rules as rules

ET = ZoneInfo("America/New_York")
DAY = "2026-12-04"          # a Friday
BARS = 78                   # 09:30 -> 15:55 inclusive


def session_df(n: int = BARS, px: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range(f"{DAY} 09:30", periods=n, freq="5min", tz=ET)
    return pd.DataFrame({"open": px, "high": px + 0.02, "low": px - 0.02,
                         "close": px, "volume": 1_000.0}, index=idx)


def at(df: pd.DataFrame, hh: int, mm: int) -> int:
    return df.index.get_loc(pd.Timestamp(f"{DAY} {hh:02d}:{mm:02d}", tz=ET))


def put(df: pd.DataFrame, hh: int, mm: int, o: float, h: float, l: float, c: float):
    i = at(df, hh, mm)
    df.iloc[i, 0:4] = [o, h, l, c]
    return df


def hourly(levels: list[tuple[float, float]], start: str = f"{DAY} 04:00") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(levels), freq="1h", tz=ET)
    return pd.DataFrame({"open": [h for h, _ in levels], "high": [h for h, _ in levels],
                         "low": [l for _, l in levels], "close": [l for _, l in levels],
                         "volume": 1_000.0}, index=idx)


def flat_after(df: pd.DataFrame, hh: int, mm: int, px: float = 100.05) -> pd.DataFrame:
    """Every bar from hh:mm on sits at px, clear of the stop and the target."""
    for i in range(at(df, hh, mm), len(df)):
        df.iloc[i, 0:4] = [px, px + 0.01, px - 0.01, px]
    return df


def crt_long(df: pd.DataFrame) -> pd.DataFrame:
    """C1/C2 at 100, a sweep of C1's low at 10:35, breakout at 10:45."""
    put(df, 10, 35, 100.00, 100.01, 99.50, 100.00)      # sweep, closes back inside
    put(df, 10, 45, 100.02, 100.12, 100.01, 100.10)     # first close above C2's high
    put(df, 10, 50, 100.10, 100.11, 100.05, 100.08)     # entry fills at this open
    return flat_after(df, 10, 55)


# --------------------------------------------------------------------------- #
# the bias filter
# --------------------------------------------------------------------------- #

def test_structure_bias_reads_higher_highs_and_higher_lows():
    h1 = hourly([(10, 9)] * 3 + [(11, 10)] * 3)
    assert rules.structure_bias(h1, pd.Timestamp(f"{DAY} 10:35", tz=ET)) == "bull"


def test_structure_bias_reads_lower_highs_and_lower_lows():
    h1 = hourly([(11, 10)] * 3 + [(10, 9)] * 3)
    assert rules.structure_bias(h1, pd.Timestamp(f"{DAY} 10:35", tz=ET)) == "bear"


def test_structure_bias_is_none_when_highs_and_lows_disagree():
    h1 = hourly([(10, 9)] * 3 + [(10.5, 8.5)] * 3)
    assert rules.structure_bias(h1, pd.Timestamp(f"{DAY} 10:35", tz=ET)) == "none"


def test_structure_bias_needs_six_completed_bars():
    h1 = hourly([(10, 9)] * 3 + [(11, 10)] * 2)
    assert rules.structure_bias(h1, pd.Timestamp(f"{DAY} 10:35", tz=ET)) == "none"


def test_bias_ignores_an_hourly_bar_that_has_not_closed_yet():
    """The 09:30 hourly bar closes at 10:30: it may not vote at 10:20."""
    h1 = hourly([(10, 9)] * 4 + [(12, 11), (12, 11), (20, 19)],
                start="2026-12-04 03:30")
    early = pd.Timestamp(f"{DAY} 10:20", tz=ET)
    late = pd.Timestamp(f"{DAY} 10:35", tz=ET)
    assert rules.structure_bias(h1, early) == "none"
    assert rules.structure_bias(h1, late) == "bull"


def test_ema_bias_above_and_below_the_average():
    up = hourly([(100 + i, 99 + i) for i in range(30)], start="2026-12-02 09:00")
    down = hourly([(130 - i, 129 - i) for i in range(30)], start="2026-12-02 09:00")
    at_ = pd.Timestamp(f"{DAY} 10:35", tz=ET)
    assert rules.ema_bias(up, at_) == "bull"
    assert rules.ema_bias(down, at_) == "bear"


def test_ema_bias_is_none_without_enough_history():
    h1 = hourly([(100 + i, 99 + i) for i in range(5)])
    assert rules.ema_bias(h1, pd.Timestamp(f"{DAY} 10:35", tz=ET)) == "none"


def test_a_bearish_bias_blocks_a_long_entry():
    h1 = hourly([(130 - i, 129 - i) for i in range(30)], start="2026-12-02 09:00")
    trade = rules.find_trade(crt_long(session_df()), h1, rules.SETUPS["crt_bias_ema"])
    assert trade is None


def test_a_matching_bias_lets_the_entry_through():
    h1 = hourly([(100 + i, 99 + i) for i in range(30)], start="2026-12-02 09:00")
    trade = rules.find_trade(crt_long(session_df()), h1, rules.SETUPS["crt_bias_ema"])
    assert trade is not None and trade["side"] == "long"


def test_missing_hourly_data_is_a_skip_not_a_crash():
    trade = rules.find_trade(crt_long(session_df()), pd.DataFrame(),
                             rules.SETUPS["crt_bias_struct"])
    assert trade is None


# --------------------------------------------------------------------------- #
# CRT
# --------------------------------------------------------------------------- #

def test_crt_sweep_then_breakout_is_a_long_above_the_sweep():
    trade = rules.find_trade(crt_long(session_df()), None, rules.SETUPS["crt"])
    assert trade is not None
    assert trade["side"] == "long"
    assert trade["entry"] == pytest.approx(100.10)          # next bar's open
    assert trade["stop"] == pytest.approx(99.98)            # C2's far extreme
    assert trade["target"] == pytest.approx(100.28)         # 1.5R above the entry
    assert trade["entry_at"].strftime("%H:%M") == "10:50"


def test_crt_breakout_without_a_sweep_is_not_a_trade():
    df = session_df()
    put(df, 10, 45, 100.02, 100.12, 100.01, 100.10)         # breakout, no sweep first
    assert rules.find_trade(df, None, rules.SETUPS["crt"]) is None


def test_crt_short_is_the_mirror_image():
    df = session_df()
    put(df, 10, 35, 100.00, 100.50, 99.99, 100.00)          # sweep above, close inside
    put(df, 10, 45, 99.98, 99.99, 99.88, 99.90)             # close below C2's low
    put(df, 10, 50, 99.90, 99.92, 99.85, 99.88)
    trade = rules.find_trade(df, None, rules.SETUPS["crt"])
    assert trade is not None
    assert trade["side"] == "short"
    assert trade["stop"] == pytest.approx(100.02)
    assert trade["target"] == pytest.approx(99.90 - 1.5 * (100.02 - 99.90))


def test_crt_does_nothing_before_the_opening_range_exists():
    df = session_df(n=11)                                    # only C1 is complete
    assert rules.find_trade(df, None, rules.SETUPS["crt"]) is None


def test_no_entry_after_the_1530_cutoff():
    df = session_df()
    put(df, 15, 20, 100.0, 100.01, 99.50, 100.00)            # sweep
    put(df, 15, 35, 100.0, 100.20, 99.99, 100.10)            # breakout, too late
    assert rules.find_trade(df, None, rules.SETUPS["crt"]) is None


def test_an_open_trade_is_flat_at_the_close():
    df = crt_long(session_df())
    trade = rules.find_trade(df, None, rules.SETUPS["crt"])
    assert trade["reason"] == "close"
    assert trade["exit_at"].strftime("%H:%M") == "15:55"
    assert trade["exit"] == pytest.approx(float(df["close"].iloc[-1]))


def test_a_bar_that_touches_stop_and_target_is_booked_as_the_stop():
    df = crt_long(session_df())
    put(df, 10, 55, 100.1, 100.9, 99.0, 100.5)               # both levels inside one bar
    trade = rules.find_trade(df, None, rules.SETUPS["crt"])
    assert trade["reason"] == "stop"
    assert trade["exit"] == pytest.approx(99.98)


def test_the_target_books_the_reward_and_not_more():
    df = crt_long(session_df())
    put(df, 10, 55, 100.1, 100.30, 100.10, 100.28)
    trade = rules.find_trade(df, None, rules.SETUPS["crt"])
    assert trade["reason"] == "target"
    assert trade["exit"] == pytest.approx(100.28)


def test_only_one_trade_per_market_per_day():
    df = crt_long(session_df())
    put(df, 11, 30, 100.0, 100.01, 99.40, 100.00)            # a second, later sweep
    trades = [rules.find_trade(df, None, rules.SETUPS["crt"])]
    assert len([t for t in trades if t]) == 1


# --------------------------------------------------------------------------- #
# ORB
# --------------------------------------------------------------------------- #

def orb_day(df: pd.DataFrame) -> pd.DataFrame:
    put(df, 10, 35, 100.02, 100.12, 99.90, 100.10)           # close above C1's high
    put(df, 10, 40, 100.10, 100.11, 100.05, 100.08)          # entry fills at this open
    return flat_after(df, 10, 45)


def test_orb_breaks_the_range_and_stops_at_the_candle_wick():
    trade = rules.find_trade(orb_day(session_df()), None, rules.SETUPS["orb"])
    assert trade is not None and trade["side"] == "long"
    assert trade["entry"] == pytest.approx(100.10)
    assert trade["stop"] == pytest.approx(99.90)             # the breakout bar's wick
    assert trade["target"] == pytest.approx(100.40)


def test_orb_midpoint_stop_is_tighter_than_the_wick():
    trade = rules.find_trade(orb_day(session_df()), None, rules.SETUPS["orb_mid"])
    assert trade["stop"] == pytest.approx(100.00)            # (C1 high + C1 low) / 2
    assert trade["target"] == pytest.approx(100.25)


def test_orb_2r_target_is_twice_the_risk():
    trade = rules.find_trade(orb_day(session_df()), None, rules.SETUPS["orb_2r"])
    assert trade["target"] == pytest.approx(100.50)


def test_orb_90m_exit_closes_at_the_deadline_not_the_target():
    df = orb_day(session_df())
    put(df, 12, 10, 100.05, 100.06, 100.00, 100.04)          # 90 minutes after 10:40
    trade = rules.find_trade(df, None, rules.SETUPS["orb_90m"])
    assert trade["reason"] == "time"
    assert trade["exit_at"].strftime("%H:%M") == "12:10"
    assert trade["exit"] == pytest.approx(100.05)


def test_a_gap_beyond_the_range_fills_at_the_next_open_not_the_signal_close():
    """The close-fill variant is the optimistic one; the default is not it."""
    df = orb_day(session_df())
    put(df, 10, 40, 100.60, 100.61, 100.55, 100.58)          # next bar gaps up
    strict = rules.find_trade(df, None, rules.SETUPS["orb"])
    loose = rules.find_trade(df, None, rules.SETUPS["orb"], fill="close")
    assert strict["entry"] == pytest.approx(100.60)
    assert loose["entry"] == pytest.approx(100.10)


# --------------------------------------------------------------------------- #
# the risk gate in measurement mode
# --------------------------------------------------------------------------- #

def engine(measure: bool) -> execution.Engine:
    return execution.Engine(
        {"engine": {"measurement_mode": measure,
                    "allow_short": True,
                    "costs": {"fee_bps": 0.0, "slip_bps": 1.0, "spread_bps": 5.0}}},
        {}, equity=10_000.0, day=DAY)


def test_measurement_mode_books_a_trade_whose_edge_is_below_cost():
    ok, why = engine(True).can_enter("QQQ", equity=10_000.0, positions={}, prices={},
                                    notional=500.0, expected_edge_bps=-2.8)
    assert ok and why == ""


def test_without_measurement_mode_the_cost_gate_still_refuses():
    ok, why = engine(False).can_enter("QQQ", equity=10_000.0, positions={}, prices={},
                                      notional=500.0, expected_edge_bps=-2.8)
    assert not ok and "cannot pay for itself" in why


# --------------------------------------------------------------------------- #
# the paper lane
# --------------------------------------------------------------------------- #

@pytest.fixture
def lane_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(lane, "STATE_PATH", tmp_path / "state" / "orb_crt.json")
    monkeypatch.setattr(lane, "JOURNAL_PATH", tmp_path / "paper" / "orb_crt_journal.jsonl")
    monkeypatch.setattr(lane, "EQUITY_PATH", tmp_path / "paper" / "orb_crt_equity.csv")
    monkeypatch.setattr(lane, "SUMMARY_PATH", tmp_path / "paper" / "summary.txt")
    (tmp_path / "paper").mkdir()
    (tmp_path / "paper" / "summary.txt").write_text(f"{DAY} | ROT +0.10% MTD | TREND flat | paper\n")
    bars5 = crt_long(session_df())
    h1 = hourly([(100 + i, 99 + i) for i in range(30)], start="2026-12-02 09:00")
    monkeypatch.setattr(lane, "fetch_bars",
                        lambda symbol, interval="5m", rng="60d": bars5 if interval == "5m" else h1)
    return tmp_path


def lane_cfg(rule: str = "crt") -> dict:
    return {"engine": {}, "orb_crt": {"rule": rule, "symbols": ["QQQ"],
                                      "mode": "measure", "measured_net_edge_bps": -2.8}}


def test_the_lane_does_nothing_while_the_session_is_open(lane_paths):
    when = datetime(2026, 12, 4, 15, 0, tzinfo=ET)
    assert lane.run(lane_cfg(), now=when) is None
    assert not lane.STATE_PATH.exists()


def test_the_lane_is_flat_on_a_weekend(lane_paths):
    assert lane.run(lane_cfg(), now=datetime(2026, 12, 5, 18, 0, tzinfo=ET)) is None
    assert not lane.STATE_PATH.exists()


def test_the_lane_books_one_trade_and_writes_the_phone_line(lane_paths):
    segment = lane.run(lane_cfg(), now=datetime(2026, 12, 4, 17, 0, tzinfo=ET))
    assert segment and segment.startswith("CRT-measure")
    state = lane.load()
    assert state["trades"] == 1
    assert state["equity"] != pytest.approx(10_000.0)
    journal = lane.JOURNAL_PATH.read_text().strip().splitlines()
    assert len(journal) == 1 and '"symbol": "QQQ"' in journal[0]
    curve = lane.EQUITY_PATH.read_text().strip().splitlines()
    assert curve[0] == "day,equity,peak,trades,net_usd" and len(curve) == 2


def test_each_market_gets_its_own_trade_and_its_own_guard(lane_paths):
    cfg = lane_cfg()
    cfg["orb_crt"]["symbols"] = ["QQQ", "SPY"]
    lane.run(cfg, now=datetime(2026, 12, 4, 17, 0, tzinfo=ET))
    assert lane.load()["trades"] == 2


def test_the_lane_does_not_trade_the_same_day_twice(lane_paths):
    when = datetime(2026, 12, 4, 17, 0, tzinfo=ET)
    first = lane.run(lane_cfg(), now=when)
    equity = lane.load()["equity"]
    second = lane.run(lane_cfg(), now=when)
    assert lane.load()["trades"] == 1
    assert lane.load()["equity"] == pytest.approx(equity)
    assert len(lane.JOURNAL_PATH.read_text().strip().splitlines()) == 1
    assert second == first          # the same line, not a fresh refusal


def test_the_lane_records_the_guard_refusal_in_the_line(lane_paths):
    state = {"version": 1, "equity": 10_000.0, "initial_equity": 10_000.0,
             "peak": 10_000.0, "day": DAY, "day_start_equity": 10_000.0,
             "started": DAY, "engine": {"sessions": {DAY: {"QQQ": {"result": "open"}}},
                                        "consecutive_losses": 0, "refusals": []}}
    lane.save(state)
    segment = lane.run(lane_cfg(), now=datetime(2026, 12, 4, 17, 0, tzinfo=ET))
    assert "refused" in segment
    assert "one entry per market per session" in segment


def test_a_market_that_lost_is_not_traded_again_that_day(lane_paths):
    state = {"version": 1, "equity": 10_000.0, "initial_equity": 10_000.0,
             "peak": 10_000.0, "day": DAY, "day_start_equity": 10_000.0,
             "started": DAY, "engine": {"sessions": {DAY: {"QQQ": {"result": "loss"}}},
                                        "consecutive_losses": 1, "refusals": []}}
    lane.save(state)
    segment = lane.run(lane_cfg(), now=datetime(2026, 12, 4, 17, 0, tzinfo=ET))
    assert "revenge block" in segment
    assert lane.load()["trades"] == 0


def test_the_summary_gains_one_segment_and_keeps_the_bot_line(lane_paths):
    lane.append_summary("CRT-measure QQQ +0.00% (0 trades since 12-04)")
    lane.append_summary("CRT-measure QQQ +0.50% (1 trades since 12-04)")
    text = lane.SUMMARY_PATH.read_text().strip()
    assert text.count("CRT-measure") == 1
    assert "+0.50%" in text and text.startswith(f"{DAY} | ROT")
