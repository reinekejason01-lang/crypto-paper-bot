"""One test per conformance rule the audit changed, or had to prove.

Each test is written to fail if the rule is removed rather than to describe the
code: it asserts the behaviour the strategy document asks for. Rules whose tests
already exist elsewhere (the CRT guards, the 1.5R geometry, the caps, the gates)
are named in the audit report instead of being duplicated here.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

import ctrader_lane as lane
import nitro_crt as nitro

ET = ZoneInfo("America/New_York")
DAY = date(2026, 12, 3)                 # Thursday
MONDAY = date(2026, 12, 7)


def frame(rows: list[tuple[float, float, float, float]], start: str,
          minutes: int = 1) -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(rows), freq=f"{minutes}min", tz=ET)
    return pd.DataFrame({"open": [r[0] for r in rows], "high": [r[1] for r in rows],
                         "low": [r[2] for r in rows], "close": [r[3] for r in rows],
                         "volume": 1_000.0}, index=idx)


@pytest.fixture
def paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name, rel in (("STATE_PATH", "state/ctrader_lane.json"),
                      ("JOURNAL_PATH", "paper/ctrader_journal.jsonl"),
                      ("SKIPS_PATH", "paper/ctrader_skips.jsonl"),
                      ("SPREAD_PATH", "paper/ctrader_spread.jsonl"),
                      ("SUMMARY_PATH", "paper/ctrader_summary.txt"),
                      ("CALENDAR_PATH", "calendar_us.json")):
        monkeypatch.setattr(lane, name, tmp_path / rel)
    return tmp_path


def cfg(**over) -> dict:
    base = {"mode": "paper", "initial_equity": 50_000.0,
            "no_bias_policy": "FIRST_ANY_DIRECTION",
            "chop": {"bars": 20, "flip_bars": 30, "wick_ratio": 1.01, "body_ratio": 0.0}}
    base.update(over)
    return {"nitro_ctrader": base}


#: C1 wide, C2 sweeps its low, C3 breaks C2's high and reaches TP. The same
#: session the lane's own replay uses, so a gate that fires here is a gate the
#: bot would really hit.
def session_rows() -> list[tuple[float, float, float, float]]:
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


def hourly(start: str = "2026-12-03 04:00", n: int = 8) -> pd.DataFrame:
    idx = pd.date_range(start, periods=n, freq="1h", tz=ET)
    return pd.DataFrame({"open": [100.0] * n, "high": [101.0] * n, "low": [99.0] * n,
                         "close": [100.0] * n, "volume": 1_000.0}, index=idx)


class FakeFeed:
    label = "fake US100"

    def __init__(self, m1: pd.DataFrame, h1: pd.DataFrame, quote=None, transport=None):
        self._m1, self._h1, self._quote = m1, h1, quote
        if transport is not None:
            self.transport = transport

    def frames(self, now):
        return self._m1, self._h1

    def quote(self):
        return self._quote


def at(hour: int, minute: int, day: int = 3) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=ET)


# --------------------------------------------------------------------------- #
# G1 / G2: the chop proxy, as the document writes it
# --------------------------------------------------------------------------- #

CHOP = {"bars": 20, "flip_bars": 30, "wick_ratio": 0.65, "body_ratio": 0.35}


def test_g1_wick_ratio_is_ratio_of_means_when_the_lane_asks_for_it():
    rows = [(90, 110, 90, 108)] + [(100, 100.1, 99.9, 100.05)] * 19
    bars = frame(rows, "2026-12-03 09:31")
    legacy = nitro.chop_score(bars, {"chop": dict(CHOP)})
    doc = nitro.chop_score(bars, {"chop": {**CHOP, "wick_mode": "ratio_of_means"}})
    assert legacy["wick_ratio"] == pytest.approx(0.7175, abs=1e-4)
    assert doc["wick_ratio"] == pytest.approx(0.2038, abs=1e-4)
    assert legacy["wick_ratio"] != doc["wick_ratio"]


def test_g1_the_two_formulas_disagree_about_the_same_session():
    # One decisive bar with a big body, nineteen wicky ones. The document's
    # measure says the window is not choppy; the mean-of-ratios one says it is.
    rows = [(90, 110, 90, 109)] + [(100, 100.1, 99.9, 100.02)] * 19
    bars = frame(rows, "2026-12-03 09:31")
    conf = {"chop": {"bars": 20, "wick_ratio": 0.65, "body_ratio": 0.35}}
    assert nitro.chop_score(bars, conf)["reject"] is True
    assert nitro.chop_score(bars, {**conf, "chop": {**conf["chop"],
                                                    "wick_mode": "ratio_of_means"}})["reject"] is False


def test_g1_flip_rate_is_scored_over_flip_bars_when_asked():
    # Ten alternating minutes, then twenty quiet ones: a 20-bar window sees no
    # flips at all, a 30-bar window still sees the nine earlier ones.
    rows = ([(100, 100.2, 99.8, 100.1), (100.1, 100.2, 99.8, 99.9)] * 5
            + [(100, 100.1, 99.9, 100)] * 20)
    bars = frame(rows, "2026-12-03 09:31")
    short = nitro.chop_score(bars, {"chop": dict(CHOP)})
    long = nitro.chop_score(bars, {"chop": {**CHOP, "flip_uses_bars": True}})
    assert short["flip_rate"] == 0.0
    assert long["flip_rate"] > 0.0


def test_g2_the_thresholds_still_decide_the_rejection():
    rows = [(100, 101, 99, 100.05)] * 20
    loose = nitro.chop_score(frame(rows, "2026-12-03 09:31"),
                             {"chop": {"bars": 20, "wick_ratio": 0.65, "body_ratio": 0.35}})
    tight = nitro.chop_score(frame(rows, "2026-12-03 09:31"),
                             {"chop": {"bars": 20, "wick_ratio": 0.99, "body_ratio": 0.05}})
    assert loose["reject"] != tight["reject"]


# --------------------------------------------------------------------------- #
# F5: the Monday rule, and the default the other lane depends on
# --------------------------------------------------------------------------- #

def test_f5_a_monday_without_a_catalyst_is_skipped_when_the_lane_opts_in():
    assert nitro.calendar_gate(MONDAY, {"require_monday_catalyst": True})["skip"] is True
    assert nitro.calendar_gate(MONDAY)["skip"] is False          # legacy default, pinned
    with_news = {"require_monday_catalyst": True,
                 "red_folder_news": {MONDAY.isoformat(): "ISM manufacturing"}}
    assert nitro.calendar_gate(MONDAY, with_news)["skip"] is False


def test_f5_the_lane_passes_the_monday_rule_into_its_calendar():
    conf = lane._conf(cfg(require_monday_catalyst=True))
    assert lane._calendar_for("ny", conf).get("require_monday_catalyst") is True
    assert lane._calendar_for("asian", conf).get("allow_weekend") is True


# --------------------------------------------------------------------------- #
# F8: a week with no red-folder news is flagged, not silently assumed
# --------------------------------------------------------------------------- #

def test_f8_a_newless_week_is_flagged_once():
    seen: list[str] = []
    rec: dict = {}
    conf = lane._conf(cfg(flag_newless_week=True))
    lane._flag_newless_week("ny", MONDAY, rec, conf, seen.append)
    assert rec["no_news_week"] is True
    assert "expect chop" in seen[0]
    lane._flag_newless_week("ny", MONDAY, rec, conf, seen.append)
    assert len(seen) == 1                       # once per window per day


# --------------------------------------------------------------------------- #
# G3 / G4: confluence grade and the order-block rule
# --------------------------------------------------------------------------- #

def h1_with_two_rejections() -> pd.DataFrame:
    rows = [(101, 101.5, 99.0, 101.0),
            (101, 101.2, 100.2, 100.6),
            (100.6, 101.0, 99.2, 100.8),
            (100.8, 101.0, 100.4, 100.9),
            (100.9, 101.1, 100.0, 100.7)]
    idx = pd.date_range("2026-12-03 04:00", periods=5, freq="1h", tz=ET)
    return pd.DataFrame({"open": [r[0] for r in rows], "high": [r[1] for r in rows],
                         "low": [r[2] for r in rows], "close": [r[3] for r in rows],
                         "volume": 1_000.0}, index=idx)


def test_g3_a_zone_that_rejected_twice_blocks_a_trade_into_it():
    h1 = h1_with_two_rejections()
    when = h1.index[-1] + pd.Timedelta(hours=2)
    assert nitro.rejections_at(h1, 100.0, when) == 2
    zone = nitro.into_rejected_zone(99.0, 101.0, "long", h1, when)
    assert zone["blocked"] is True and zone["level"] == pytest.approx(100.0)
    assert "rejected price 2x" in zone["why"]


def test_g3_a_target_away_from_the_zone_is_not_blocked():
    h1 = h1_with_two_rejections()
    when = h1.index[-1] + pd.Timedelta(hours=2)
    assert nitro.into_rejected_zone(99.0, 99.8, "long", h1, when)["blocked"] is False


def test_g4_confluence_grades_a_rejected_level_above_one_that_never_rejected():
    h1 = h1_with_two_rejections()
    when = h1.index[-1] + pd.Timedelta(hours=2)
    aplus = nitro.confluence(100.0, "long", h1, when)
    plain = nitro.confluence(108.0, "long", h1, when)
    assert aplus["grade"] == "A+" and "rejected 2x" in aplus["why"]
    assert plain["grade"] == "B" and plain["why"] == ""


def test_g4_the_lane_refuses_a_trade_into_a_rejected_zone(paths):
    h1 = h1_with_two_rejections()
    when = h1.index[-1] + pd.Timedelta(hours=1)
    trade = {"setup": "long-15-x", "side": "long", "entry": 99.4, "target": 101.4,
             "entry_at": when}
    conf = lane._conf(cfg(rejected_zone_rule=True))
    rules = lane.rules_conf(conf, "ny")
    verdict = lane._grade(trade, h1, rules, conf)
    assert verdict["blocked"] is True
    assert "into a 1h zone" in verdict["why"]
    off = lane._conf(cfg(rejected_zone_rule=False))
    assert lane._grade(trade, h1, lane.rules_conf(off, "ny"), off)["blocked"] is False


def test_g4_the_grade_reaches_the_open_record_and_the_journal(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly())
    seen: list[str] = []
    state = lane._fresh(lane._conf(cfg()))
    lane.session_state(state, "ny", DAY)["started"] = at(9, 30).isoformat()
    state = lane.poll_once(cfg(), "ny", now=at(10, 30), state=state, feed=feed,
                           log=seen.append, write=False)
    assert any(" grade " in message for message in seen), "the line must name the grade"
    journal = json.loads((paths / "paper/ctrader_journal.jsonl").read_text().splitlines()[0])
    assert journal["grade"] in ("A+", "B")
    assert journal["level"] == pytest.approx(101.5)   # C2's opposite extreme, not the entry


# --------------------------------------------------------------------------- #
# E2: a second entry needs A+ (unreachable today, true the day the cap rises)
# --------------------------------------------------------------------------- #

def test_e2_a_second_entry_without_confluence_is_refused(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly())
    seen: list[str] = []
    conf = lane._conf(cfg(second_entry_requires_aplus=True))
    state = lane._fresh(conf)
    rec = lane.session_state(state, "ny", DAY)
    rec["started"] = at(9, 30).isoformat()
    rec["trades"] = 1                                    # one already taken today
    state = lane.poll_once(cfg(second_entry_requires_aplus=True), "ny", now=at(10, 30),
                           state=state, feed=feed, log=seen.append, write=False)
    assert state["sessions"]["ny"]["open"] == {}
    assert any("second entry needs A+" in message for message in seen)


# --------------------------------------------------------------------------- #
# A13: a setup with no bias behind it is a reduced-grade trade
# --------------------------------------------------------------------------- #

def test_a13_a_biasless_setup_is_sized_down(paths):
    def opened(mult: float) -> float:
        feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly())
        seen: list[str] = []
        state = lane._fresh(lane._conf(cfg(no_bias_risk_multiplier=mult)))
        lane.session_state(state, "ny", DAY)["started"] = at(9, 30).isoformat()
        lane.poll_once(cfg(no_bias_risk_multiplier=mult), "ny", now=at(10, 30),
                       state=state, feed=feed, log=seen.append, write=False)
        line = [m for m in seen if " OPEN " in m][0]
        return float(line.split(" units")[0].split()[-1])

    assert opened(0.5) == pytest.approx(opened(1.0) / 2.0, rel=1e-6)


# --------------------------------------------------------------------------- #
# E5: the bell flattens whatever is still open
# --------------------------------------------------------------------------- #

def open_position(entry: float = 101.6) -> dict:
    return {"setup": "long-15-2026-12-03T10:00", "side": "long", "tf": 15,
            "entry": entry, "stop": entry - 0.27, "target": entry + 0.4,
            "risk": 0.27, "entry_at": at(10, 0), "units": 100.0, "volume": 10_000,
            "notional": entry * 100.0, "risk_usd": 27.0, "grade": "B",
            "grade_why": "", "level": entry, "position_id": None, "fill": entry}


def test_e5_a_position_still_open_at_the_bell_is_closed_and_journalled(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly())
    state = lane._fresh(lane._conf(cfg()))
    rec = lane.session_state(state, "ny", DAY)
    rec["started"] = at(9, 30).isoformat()
    rec["open"]["long-15-2026-12-03T10:00"] = open_position()
    state = lane.poll_once(cfg(), "ny", now=at(13, 0), state=state, feed=feed, write=False)
    rec = state["sessions"]["ny"]
    assert rec["open"] == {}
    assert rec["trades"] == 1
    journal = json.loads((paths / "paper/ctrader_journal.jsonl").read_text().splitlines()[0])
    assert journal["why"] == "session end"
    assert "session over" in rec["line"]


def test_e5_the_flat_charges_the_round_trip_cost(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly())
    state = lane._fresh(lane._conf(cfg()))
    rec = lane.session_state(state, "ny", DAY)
    rec["started"] = at(9, 30).isoformat()
    rec["open"]["long-15-2026-12-03T10:00"] = open_position()
    before = state["equity"]
    state = lane.poll_once(cfg(), "ny", now=at(13, 0), state=state, feed=feed, write=False)
    assert state["equity"] != before
    journal = json.loads((paths / "paper/ctrader_journal.jsonl").read_text().splitlines()[0])
    gross = (journal["exit"] - journal["entry"]) * journal["units"]
    assert journal["net_usd"] < gross          # the spread and slippage were charged


# --------------------------------------------------------------------------- #
# H1 / H3: the two stop-and-diagnose limits
# --------------------------------------------------------------------------- #

def test_h1_fifteen_r_of_drawdown_trips_the_kill_switch(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly())
    conf = lane._conf(cfg(max_drawdown_r=15.0))
    state = lane._fresh(conf)
    state["risk_ref_usd"] = 300.0
    state["peak"] = 50_000.0
    state["equity"] = 44_500.0                           # 11% down, 18.3R
    state["day_start_equity"] = 44_500.0
    state = lane.poll_once(cfg(max_drawdown_r=15.0), "ny", now=at(9, 31), state=state,
                           feed=feed, write=False)
    assert state["kill_switch_tripped"] is True
    assert "18.3R" in state["halted_reason"] and "stop-and-diagnose" in state["halted_reason"]


def test_h1_under_the_limit_the_book_keeps_trading(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly())
    conf = lane._conf(cfg(max_drawdown_r=15.0))
    state = lane._fresh(conf)
    state["risk_ref_usd"] = 300.0
    state["peak"] = 50_000.0
    state["equity"] = 49_000.0                           # 3.3R
    state["day_start_equity"] = 49_000.0
    state = lane.poll_once(cfg(max_drawdown_r=15.0), "ny", now=at(9, 31), state=state,
                           feed=feed, write=False)
    assert state["kill_switch_tripped"] is False


def test_h1_the_profit_factor_gate_refuses_a_thin_book():
    import guard
    assert guard.profit_factor_ok([10, -5, -5]) == (False, 1.0)
    ok, pf = guard.profit_factor_ok([30, -10, -10])
    assert ok is True and pf == pytest.approx(1.5)
    # no losses yet is not a pass: an infinite PF is not evidence of an edge
    assert guard.profit_factor_ok([10]) == (False, None)


def test_h4_a_day_level_skip_is_written_to_the_skip_journal(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly())
    state = lane._fresh(lane._conf(cfg(no_bias_policy="SKIP")))
    lane.session_state(state, "ny", DAY)["started"] = at(9, 30).isoformat()
    lane.poll_once(cfg(no_bias_policy="SKIP"), "ny", now=at(10, 30), state=state,
                   feed=feed, write=False)
    lines = (paths / "paper/ctrader_skips.jsonl").read_text().strip().splitlines()
    reasons = {json.loads(line)["reason"] for line in lines}
    assert "no bias" in reasons


def test_the_line_before_a_window_says_it_is_waiting(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly())
    state = lane.poll_once(cfg(), "asian", now=at(9, 0), feed=feed, write=False)
    assert "waiting for the asian window" in state["last_line"]


def test_h3_fifty_worse_than_modelled_fills_stop_the_lane():
    log: list[str] = []
    state = {"slippage_bps": [5.0] * 50}
    lane._check_slippage_drift(state, lane._conf(cfg()), log.append)
    assert state["kill_switch_tripped"] is True
    assert "stop and diagnose" in state["halted_reason"]


def test_h3_forty_nine_fills_is_not_a_verdict_yet():
    state = {"slippage_bps": [5.0] * 49}
    lane._check_slippage_drift(state, lane._conf(cfg()), None)
    assert state.get("kill_switch_tripped") is not True


# --------------------------------------------------------------------------- #
# H4 / H5: every skip has a reason, and the journal cannot double an order
# --------------------------------------------------------------------------- #

def test_h4_an_invalid_candle_is_logged_with_its_rule():
    pair = frame([(100, 102, 99, 101), (101, 104, 100.5, 103.5)], "2026-12-03 09:30", 15)
    assert nitro.pattern_reject(pair).startswith("B4")
    swept = frame([(100, 102, 99, 101), (101, 102.5, 97, 99.5)], "2026-12-03 09:30", 15)
    assert nitro.pattern_reject(swept).startswith("B5")


def test_h4_the_planner_keeps_the_pattern_rejection_off_unless_asked(monkeypatch):
    bars = frame([(100, 101, 99, 100.5)] * 60, "2026-12-03 19:00")
    monkeypatch.setattr(nitro, "crt", lambda pair, cfg=None: None)
    base = {"no_bias_policy": "FIRST_ANY_DIRECTION",
            "chop": {**CHOP, "wick_ratio": 1.01, "body_ratio": 0.0},
            "session": {"start": "19:00", "entry_cutoff": "22:00", "flat": "22:00"}}
    quiet = nitro.plan_session(bars, hourly(), DAY, dict(base))
    assert not any(s["code"] == "pattern" for s in quiet.skips)
    loud = nitro.plan_session(bars, hourly(), DAY, {**base, "log_pattern_rejects": True})
    pattern = [s for s in loud.skips if s["code"] == "pattern"]
    assert pattern and pattern[0]["why"].startswith("B5")


def test_h5_the_journal_refuses_to_write_the_same_setup_twice(paths):
    trade = {"session": "ny", "setup": "long-30-2026-12-03T10:00", "side": "long",
             "tf": 30, "entry_at": str(at(10, 0)), "entry": 101.6, "stop": 101.33,
             "target": 102.0, "exit": 102.0, "why": "target", "units": 100.0,
             "risk_usd": 27.0, "net": 40.0, "grade": "B", "level": 101.6}
    assert lane._journal(DAY, trade) is True
    assert lane._journal(DAY, trade) is False
    lines = (paths / "paper/ctrader_journal.jsonl").read_text().strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["setup"] == trade["setup"]


# --------------------------------------------------------------------------- #
# F1 / F2 / F3: the windows in exchange time, with DST handled
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("day,hour,minute,expected", [
    (date(2026, 12, 3), 9, 30, True),      # EST
    (date(2026, 12, 3), 12, 0, False),     # cutoff
    (date(2026, 7, 9), 9, 30, True),       # EDT, same clock time in ET
])
def test_f1_the_new_york_window_is_measured_on_the_et_clock(day, hour, minute, expected):
    conf = lane._conf(cfg())
    start, cutoff, flat = lane.session_times(conf, "ny", day)
    moment = datetime(day.year, day.month, day.day, hour, minute, tzinfo=ET)
    inside = start <= moment < cutoff
    assert inside is expected
    assert start.hour == 9 and start.minute == 30
    assert flat.hour == 13


def test_f2_the_asian_window_runs_to_its_own_flat():
    conf = lane._conf(cfg())
    start, cutoff, flat = lane.session_times(conf, "asian", DAY)
    assert (start.hour, cutoff.hour, flat.hour) == (19, 22, 22)
    assert start.tzinfo is not None
    assert flat == cutoff                     # the window ends at its own bell
    ny_start, ny_cutoff, ny_flat = lane.session_times(conf, "ny", DAY)
    assert ny_flat > ny_cutoff                # NY keeps a hard flat after the cutoff


def test_f3_the_cutoff_reaches_the_planner_as_a_hard_gate():
    # plan_session drops any setup whose candle 3 would end past this cutoff; the
    # pinned replay in fixtures/nitro_plan_golden.json carries that "candle 3
    # falls outside the entry window" skip, so the gate is exercised there too.
    conf = lane._conf(cfg())
    _start, cutoff, _flat = lane.session_times(conf, "ny", DAY)
    assert (cutoff.hour, cutoff.minute) == (12, 0)
    assert lane.rules_conf(conf, "ny")["session"]["entry_cutoff"] == "12:00"


# --------------------------------------------------------------------------- #
# E1: one cap per window, and the engine's own one-entry rule underneath
# --------------------------------------------------------------------------- #

def test_e1_a_cap_of_zero_takes_no_trade_and_says_why():
    # The cap has to be the thing that stops the trade, not the engine underneath
    # it: at zero, the setup the replay normally takes is refused with "trade cap".
    bars = frame(session_rows(), "2026-12-03 09:30")
    plan = nitro.plan_session(bars, hourly(), DAY, {
        "max_trades_per_day": 0, "no_bias_policy": "FIRST_ANY_DIRECTION",
        "chop": {**CHOP, "wick_ratio": 1.01, "body_ratio": 0.0},
        "session": {"start": "09:30", "entry_cutoff": "12:00", "flat": "13:00"}})
    assert plan.trades == []
    assert any(s["code"] == "trade cap" for s in plan.skips)


def test_pass3_no_entry_before_its_fill_bar_has_closed(paths):
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly())
    state = lane._fresh(lane._conf(cfg()))
    lane.session_state(state, "ny", DAY)["started"] = at(9, 30).isoformat()
    early = lane.poll_once(cfg(), "ny", now=at(9, 46), state=state, feed=feed, write=False)
    assert early["sessions"]["ny"]["open"] == {}
    later = lane.poll_once(cfg(), "ny", now=at(10, 30), state=early, feed=feed, write=False)
    assert later["sessions"]["ny"]["trades"] == 1


def test_pass3_a_forming_bar_is_dropped_before_the_engine_sees_it():
    bars = frame(session_rows(), "2026-12-03 09:30")
    kept = lane.frame_from_bars(bars, 1, at(9, 47))
    assert kept.index[-1] == pd.Timestamp(at(9, 46))     # 09:47 is still forming


def test_f1_dst_moves_the_utc_clock_and_not_the_et_clock():
    conf = lane._conf(cfg())
    winter = lane.session_times(conf, "ny", date(2026, 12, 3))[0].astimezone(timezone.utc)
    summer = lane.session_times(conf, "ny", date(2026, 7, 9))[0].astimezone(timezone.utc)
    assert (winter.hour, winter.minute) == (14, 30)      # 09:30 EST
    assert (summer.hour, summer.minute) == (13, 30)      # 09:30 EDT


def test_e1_the_cap_is_never_above_two_and_the_engine_holds_one_per_market(paths):
    conf = lane._conf(cfg())
    assert int(lane.rules_conf(conf, "ny")["max_trades_per_day"]) <= 2
    feed = FakeFeed(frame(session_rows(), "2026-12-03 09:30"), hourly())
    state = lane.poll_once(cfg(), "ny", now=at(9, 32), feed=feed, write=False)
    state = lane.poll_once(cfg(), "ny", now=at(10, 30), state=state, feed=feed, write=False)
    assert state["sessions"]["ny"]["trades"] == 1
