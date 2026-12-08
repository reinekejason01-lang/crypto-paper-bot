"""The US100 lane: both windows, their caps, their gates, and what it books.

The replay tests use the same synthetic session as the Alpaca lane's, moved to
each window's clock, so the two lanes can only agree on a decision if they are
running the same engine. The rest pins the things that are new: the Asian
window's own calendar, the two independent trade caps, the spread gate, and the
line that says whether an order was sent.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

import cost_model
import ctrader_lane as lane
import nitro_crt as nitro

ET = ZoneInfo("America/New_York")
DAY = date(2026, 12, 3)                       # a Thursday: the Asian window trades it
FRIDAY = date(2026, 12, 4)


# --------------------------------------------------------------------------- #
# bars, as the others build them
# --------------------------------------------------------------------------- #

def frame(rows: list[tuple[float, float, float, float]], start: str) -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(rows), freq="1min", tz=ET)
    return pd.DataFrame({"open": [r[0] for r in rows], "high": [r[1] for r in rows],
                         "low": [r[2] for r in rows], "close": [r[3] for r in rows],
                         "volume": 1_000.0}, index=idx)


def hourly(start: str, n: int = 8) -> pd.DataFrame:
    idx = pd.date_range(start, periods=n, freq="1h", tz=ET)
    return pd.DataFrame({"open": [100.0] * n, "high": [101.0] * n, "low": [99.0] * n,
                         "close": [100.0] * n, "volume": 1_000.0}, index=idx)


def session_rows() -> list[tuple[float, float, float, float]]:
    """C1 09:30-09:45 wide, C2 sweeps its low, C3 breaks C2's high and reaches TP."""
    rows = [(100, 100.1, 99.9, 100)] * 15
    rows[6] = (100, 102.0, 100.0, 101.0)
    rows[8] = (100, 100.4, 99.0, 99.4)
    rows += [(101, 101.2, 100.6, 101.0)] * 14 + [(101, 101.5, 98.5, 100.5)]
    rows += [(100.5, 100.8, 100.4, 100.6),
             (100.6, 101.0, 100.5, 100.7),
             (100.7, 101.6, 100.6, 101.6),
             (101.6, 102.1, 101.5, 102.0),
             (102.0, 102.2, 101.9, 102.1)]
    return rows


class FakeFeed:
    """Bars and a quote, no socket. Records nothing it should not be asked to do."""

    label = "fake US100"

    def __init__(self, m1: pd.DataFrame, h1: pd.DataFrame, quote: dict | None = None):
        self._m1, self._h1, self._quote = m1, h1, quote
        self.places = 0

    def frames(self, now):
        return self._m1, self._h1

    def quote(self):
        return self._quote

    def place(self, trade):
        self.places += 1
        return None


@pytest.fixture
def paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(lane, "STATE_PATH", tmp_path / "state/ctrader_lane.json")
    monkeypatch.setattr(lane, "JOURNAL_PATH", tmp_path / "paper/ctrader_journal.jsonl")
    monkeypatch.setattr(lane, "SKIPS_PATH", tmp_path / "paper/ctrader_skips.jsonl")
    monkeypatch.setattr(lane, "SPREAD_PATH", tmp_path / "paper/ctrader_spread.jsonl")
    monkeypatch.setattr(lane, "SUMMARY_PATH", tmp_path / "paper/ctrader_summary.txt")
    monkeypatch.setattr(lane, "CALENDAR_PATH", tmp_path / "calendar_us.json")
    return tmp_path


#: The replay tests isolate the entry geometry: the bias and chop gates are
#: measured by their own tests above, exactly as the Alpaca lane's replay does.
REPLAY = {"no_bias_policy": "FIRST_ANY_DIRECTION",
          "chop": {"bars": 20, "flip_bars": 30, "wick_ratio": 1.01, "body_ratio": 0.0}}


def cfg(**over) -> dict:
    return {"nitro_ctrader": {"mode": "paper", "initial_equity": 50_000.0,
                              **REPLAY, **over}}


def at(hour: int, minute: int) -> datetime:
    return datetime(2026, 12, 3, hour, minute, tzinfo=ET)


# --------------------------------------------------------------------------- #
# session selection and hours
# --------------------------------------------------------------------------- #

def test_both_windows_run_by_default():
    assert lane.selected_sessions(lane._conf(cfg())) == ["ny", "asian"]


def test_one_window_or_neither():
    assert lane.selected_sessions(lane._conf(cfg()), "asian") == ["asian"]
    assert lane.selected_sessions(lane._conf(cfg()), "none") == []


def test_a_disabled_window_is_not_run():
    conf = lane._conf(cfg(sessions={"asian": {"enabled": False}}))
    assert lane.selected_sessions(conf, "both") == ["ny"]
    assert lane.selected_sessions(conf, "asian") == []


def test_an_unknown_session_name_is_refused():
    with pytest.raises(ValueError):
        lane.selected_sessions(lane._conf(cfg()), "tokyo")


def test_two_windows_cannot_share_one_long_running_job():
    # 09:30 to 22:00 is 12.5 hours against a 240-minute job cap, so a loop gets
    # one window and a single evaluation may still cover both.
    with pytest.raises(ValueError, match="one job per window"):
        lane.selected_sessions(lane._conf(cfg()), "both", looping=True)
    assert lane.selected_sessions(lane._conf(cfg()), "both", looping=False) == ["ny", "asian"]
    assert lane.selected_sessions(lane._conf(cfg()), "asian", looping=True) == ["asian"]


def test_each_window_keeps_its_own_hours_and_cap():
    conf = lane._conf(cfg(sessions={"asian": {"max_trades_per_day": 1}}))
    ny, asian = lane.rules_conf(conf, "ny"), lane.rules_conf(conf, "asian")
    assert (ny["session"]["start"], ny["session"]["flat"]) == ("09:30", "13:00")
    assert (asian["session"]["start"], asian["session"]["flat"]) == ("19:00", "22:00")
    assert asian["max_trades_per_day"] == 1
    assert ny["max_trades_per_day"] == 2
    # nothing else about the rules moves between the windows
    assert ny["target_r"] == asian["target_r"] == 1.5
    assert ny["min_stop_pct"] == asian["min_stop_pct"] == 0.25


# --------------------------------------------------------------------------- #
# the Asian calendar
# --------------------------------------------------------------------------- #

def test_the_asian_window_does_not_trade_friday_evening():
    gate = lane.session_gate("asian", FRIDAY)
    assert gate["skip"] is True and "Friday" in gate["why"]


def test_the_asian_window_does_trade_the_sunday_futures_open():
    assert lane.session_gate("asian", date(2026, 12, 6))["skip"] is False


def test_the_asian_window_skips_a_holiday():
    gate = lane.session_gate("asian", date(2026, 12, 25))
    assert gate["skip"] is True and "Christmas" in gate["why"]


def test_the_new_york_window_still_uses_the_equity_calendar():
    assert lane.session_gate("ny", date(2026, 12, 5))["skip"] is True   # Saturday
    assert lane.session_gate("ny", date(2026, 12, 25))["skip"] is True  # Christmas
    assert lane.session_gate("ny", DAY)["skip"] is False


def test_a_weekend_is_still_a_weekend_without_the_opt_in():
    assert nitro.calendar_gate(date(2026, 12, 6))["skip"] is True
    assert nitro.calendar_gate(date(2026, 12, 6),
                               {"allow_weekend": True})["skip"] is False


# --------------------------------------------------------------------------- #
# replay: the same session, both clocks
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("session,start,first,second", [
    ("ny", "2026-12-03 09:30", at(9, 32), at(10, 30)),
    ("asian", "2026-12-03 19:00", at(19, 2), at(20, 30)),
])
def test_each_window_takes_the_same_setup_and_books_it(paths, session, start, first, second):
    feed = FakeFeed(frame(session_rows(), start), hourly("2026-12-03 04:00"))
    state = lane.poll_once(cfg(), session, now=first, feed=feed, write=False)
    state = lane.poll_once(cfg(), session, now=second, state=state, feed=feed, write=False)

    rec = state["sessions"][session]
    assert rec["trades"] == 1
    assert rec["done"], "the setup must be marked done so a 15-second poll cannot repeat it"
    journal = (paths / "paper/ctrader_journal.jsonl").read_text().strip().splitlines()
    assert len(journal) == 1
    rec = json.loads(journal[0])
    assert rec["session"] == session
    assert rec["side"] == "long" and rec["why"] == "target"
    # The levels are the engine's, unchanged: entry off the trigger bar's open,
    # stop derived for 1.5R from C1's high, target at C1's high.
    assert rec["entry"] == pytest.approx(101.6)
    assert rec["target"] == pytest.approx(102.0)
    assert rec["stop"] == pytest.approx(101.6 - (102.0 - 101.6) / 1.5)
    assert rec["net_usd"] > 0


def test_the_line_says_paper_and_that_nothing_was_sent(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly("2026-12-03 04:00"))
    state = lane.poll_once(cfg(), "ny", now=at(9, 32), feed=feed, write=False)
    state = lane.poll_once(cfg(), "ny", now=at(10, 30), state=state, feed=feed, write=False)
    line = state["last_line"]
    assert line.startswith("CTRADER-PAPER")
    assert "no order sent" in line
    assert feed.places == 0


def test_demo_mode_without_a_transport_still_reports_paper(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly("2026-12-03 04:00"))
    state = lane.poll_once(cfg(mode="demo"), "ny", now=at(9, 32), feed=feed, write=False)
    state = lane.poll_once(cfg(mode="demo"), "ny", now=at(10, 30), state=state,
                           feed=feed, write=False)
    assert state["last_line"].startswith("CTRADER-PAPER")
    assert "no order sent" in state["last_line"]


# --------------------------------------------------------------------------- #
# the gates
# --------------------------------------------------------------------------- #

def test_a_window_that_starts_late_stands_down(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 19:00"), hourly("2026-12-03 04:00"))
    state = lane.poll_once(cfg(), "asian", now=at(19, 15), feed=feed, write=False)
    assert "late start" in state["last_line"]
    assert state["sessions"]["asian"]["trades"] == 0


def test_a_window_after_its_flat_stands_down(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 19:00"), hourly("2026-12-03 04:00"))
    state = lane.poll_once(cfg(), "asian", now=at(22, 1), feed=feed, write=False)
    assert "session over" in state["last_line"]


def test_a_spread_wider_than_the_limit_blocks_the_entry(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly("2026-12-03 04:00"),
                    quote={"bid": 25_000.0, "ask": 25_010.0})
    state = lane.poll_once(cfg(), "ny", now=at(9, 31), feed=feed, write=False)
    assert "spread" in state["last_line"] and "above the" in state["last_line"]
    assert state["sessions"]["ny"]["trades"] == 0


def test_a_tight_spread_is_recorded_as_a_sample(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly("2026-12-03 04:00"),
                    quote={"bid": 25_000.0, "ask": 25_001.0})
    lane.poll_once(cfg(), "ny", now=at(9, 31), feed=feed, write=False)
    sample = json.loads((paths / "paper/ctrader_spread.jsonl").read_text().strip())
    assert sample["spread_points"] == pytest.approx(1.0)
    assert sample["spread_bps"] == pytest.approx(0.4)
    assert lane.spread_summary(paths / "paper/ctrader_spread.jsonl")["median_bps"] == 0.4


# --------------------------------------------------------------------------- #
# the two books
# --------------------------------------------------------------------------- #

def test_the_two_windows_keep_separate_books_on_one_account(paths):
    state = lane._fresh(lane._conf(cfg()))
    ny = lane.session_state(state, "ny", DAY)
    asian = lane.session_state(state, "asian", DAY)
    ny["done"].append("long-15-2026-12-04T10:00")
    assert asian["done"] == []
    assert ny["engine"] is not asian["engine"]
    ny["engine"]["entries_total"] = 1
    assert "entries_total" not in asian["engine"]


def test_a_new_day_resets_a_window_but_not_the_account(paths):
    state = lane._fresh(lane._conf(cfg()))
    rec = lane.session_state(state, "ny", DAY)
    rec["trades"] = 2
    rec["done"].append("x")
    again = lane.session_state(state, "ny", date(2026, 12, 7))
    assert again["trades"] == 0 and again["done"] == []
    assert state["equity"] == 50_000.0


# --------------------------------------------------------------------------- #
# cost, in R
# --------------------------------------------------------------------------- #

def test_a_one_point_spread_on_25000_is_04_bps_of_notional():
    assert cost_model.spread_bps(25_000.0, 25_001.0) == pytest.approx(0.4)


def test_cost_in_r_at_the_quarter_percent_floor():
    assert cost_model.cost_in_r(4.0, 0.25) == pytest.approx(0.16)
    assert cost_model.cost_in_r(0.4, 0.25) == pytest.approx(0.016)


def test_a_quote_that_is_not_a_quote_is_refused():
    with pytest.raises(ValueError):
        cost_model.spread_bps(0.0, 25_000.0)


# --------------------------------------------------------------------------- #
# the shipped config
# --------------------------------------------------------------------------- #

def test_the_shipped_config_runs_both_windows_on_demo_us100():
    from conftest import ROOT
    raw = json.loads((ROOT / "config.json").read_text())["nitro_ctrader"]
    assert raw["mode"] == "paper"                  # nothing is sent until KYC clears
    assert raw["symbol"] == "US100"
    assert raw["sessions_mode"] == "both"
    assert set(raw["sessions"]) == {"ny", "asian"}
    assert raw["min_stop_pct"] == 0.25             # the floor is not loosened here
    assert raw["costs"]["spread_bps"] == pytest.approx(
        lane._conf({"nitro_ctrader": raw})["costs"]["spread_bps"])
    assert raw["costs"]["fee_bps"] == 0.0          # spread-only instrument
