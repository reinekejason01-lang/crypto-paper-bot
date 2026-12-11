"""Resume logic for the split Nitro session.

A session is now several short runs. These tests pin the four things that make
that safe: the loop exits before the job limit, a second run is not treated as
a late start, an open position survives the hand-off, and a closed trade is
counted exactly once.

No network and no broker: bars, the plan and the execution engine are stubbed
so the tests exercise the lane's own state handling.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

import nitro_crt as nitro
import nitro_crt_lane as lane

ET = ZoneInfo("America/New_York")
DAY = "2026-12-04"                       # a Friday
CFG = {"nitro": {"symbols": {"QQQ": "MNQ"}}}
KEY = "long-15-2026-12-04T09:45:00-05:00"


class Clock:
    """One minute per sleep, so a loop can be run without real waiting."""

    def __init__(self, start: datetime):
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def sleep(self, _seconds: float) -> None:
        self.now += timedelta(minutes=1)


class Log:
    def __init__(self):
        self.lines: list[str] = []

    def __call__(self, text: str) -> None:
        self.lines.append(str(text))

    def flush(self) -> None:
        pass


class Engine:
    """The lane's engine calls, without sizing rules or guards."""

    effective_risk_pct = 0.75

    def __init__(self):
        self.entries = 0
        self.exits = 0

    def size_position(self, equity, entry, risk):
        return 25_000.0, 1

    def can_enter(self, *args, **kwargs):
        return True, ""

    def note_entry(self, *args, **kwargs):
        self.entries += 1

    def net_pnl(self, entry, exit_px, qty):
        return (float(exit_px) - float(entry)) * float(qty)

    def record_exit(self, *args, **kwargs):
        self.exits += 1

    def refusals_today(self):
        return []


@pytest.fixture
def lane_paths(tmp_path, monkeypatch):
    paths = {
        "STATE_PATH": tmp_path / "state" / "nitro_crt.json",
        "JOURNAL_PATH": tmp_path / "paper" / "nitro_crt_journal.jsonl",
        "SKIPS_PATH": tmp_path / "paper" / "nitro_skips.jsonl",
        "SUMMARY_PATH": tmp_path / "paper" / "summary.txt",
    }
    for name, path in paths.items():
        monkeypatch.setattr(lane, name, path)
    return paths


@pytest.fixture
def stubbed(tmp_path, monkeypatch, lane_paths):
    """Bars, plan and engine replaced; the lane's state handling stays real."""
    bars = pd.DataFrame(
        {"open": [100.0] * 5, "high": [101.0] * 5, "low": [99.0] * 5,
         "close": [100.5] * 5, "volume": [1_000.0] * 5},
        index=pd.date_range("2026-12-04 09:31", periods=5, freq="1min", tz=ET))
    monkeypatch.setattr(lane, "fetch_bars", lambda *a, **k: bars)
    engine = Engine()
    monkeypatch.setattr(lane, "_engine", lambda *a, **k: engine)

    def use_plan(why: str, exit_px: float) -> None:
        def make(*_args, **_kwargs):
            return nitro.Decision(day=datetime.fromisoformat(DAY).date(),
                                  bias={"state": "BULL", "why": ""}, trades=[{
                "setup": KEY, "side": "long", "tf": 15,
                "c3": "2026-12-04T09:45:00-05:00",
                "entry_at": pd.Timestamp("2026-12-04 09:40", tz=ET),
                "entry": 100.0, "stop": 98.9, "target": 101.6, "risk": 1.1,
                "exit_at": pd.Timestamp("2026-12-04 12:59", tz=ET),
                "exit": exit_px, "why": why, "r": 1.5,
            }])
        monkeypatch.setattr(nitro, "plan_session", make)
    return {"engine": engine, "use_plan": use_plan}


def _seed(state_path: Path) -> None:
    conf = lane._conf(CFG)
    state = lane._fresh(conf)
    state["day"] = DAY
    state["started"] = DAY
    lane.save(state, state_path)


def _run(why: str, exit_px: float, now: datetime) -> dict:
    state = lane.load()
    state = lane.poll_once(CFG, state, now=now, write=True)
    return state


def test_an_open_position_survives_the_handoff_and_is_never_duplicated(stubbed, lane_paths):
    _seed(lane_paths["STATE_PATH"])
    stubbed["use_plan"]("session end", 100.4)

    first = _run("session end", 100.4, datetime(2026, 12, 4, 10, 0, tzinfo=ET))
    assert list(first["open"]) == [KEY]
    assert first["trades"] == 0

    # A second run loads the file, not the first run's memory.
    reloaded = lane.load(lane_paths["STATE_PATH"])
    assert list(reloaded["open"]) == [KEY], "the open position must be in the committed state"

    second = _run("session end", 100.4, datetime(2026, 12, 4, 10, 30, tzinfo=ET))
    assert list(second["open"]) == [KEY], "the same setup must not be opened twice"
    assert second["trades"] == 0
    assert not lane_paths["JOURNAL_PATH"].exists(), "an open position is not a booked trade"


def test_a_trade_is_booked_once_across_runs(stubbed, lane_paths):
    _seed(lane_paths["STATE_PATH"])
    stubbed["use_plan"]("session end", 100.4)
    _run("session end", 100.4, datetime(2026, 12, 4, 10, 0, tzinfo=ET))

    stubbed["use_plan"]("target", 101.6)
    closed = _run("target", 101.6, datetime(2026, 12, 4, 11, 0, tzinfo=ET))
    assert closed["open"] == {}
    assert closed["trades"] == 1
    assert KEY in closed["done"]
    assert closed["equity"] == pytest.approx(100_400.0)
    lines = lane_paths["JOURNAL_PATH"].read_text().strip().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["why"] == "target"

    # Yet another run must not reopen or rebook it.
    again = _run("target", 101.6, datetime(2026, 12, 4, 11, 30, tzinfo=ET))
    assert again["trades"] == 1
    assert again["equity"] == pytest.approx(100_400.0)
    assert len(lane_paths["JOURNAL_PATH"].read_text().strip().splitlines()) == 1


def test_a_second_run_on_the_same_day_is_not_a_late_start():
    conf = lane._conf(CFG)
    state = {"day": DAY}
    ok, why = lane._session_state(conf, datetime(2026, 12, 4, 11, 0, tzinfo=ET), state)
    assert ok and why == ""

    # A first run that missed the open has no day yet: that one stands down.
    ok, why = lane._session_state(conf, datetime(2026, 12, 4, 11, 0, tzinfo=ET), {})
    assert not ok and "late start" in why


def test_the_loop_stops_on_its_own_budget_and_says_how_far_it_got(lane_paths, monkeypatch):
    clock = Clock(datetime(2026, 12, 4, 9, 31, tzinfo=ET))
    log = Log()

    def fake_poll(cfg, state, now=None, log=None, write=True):
        state["last_line"] = "NITRO-measure 0 trades +0.00% (bias BULL) | today no trade"
        return state

    monkeypatch.setattr(lane, "poll_once", fake_poll)
    lane.save({**lane._fresh(lane._conf(CFG)), "day": DAY}, lane_paths["STATE_PATH"])

    state = lane.loop(CFG, log=log, interval=1.0, now_fn=clock,
                      max_minutes=10.0, sleep_fn=clock.sleep)

    elapsed = (clock.now - datetime(2026, 12, 4, 9, 31, tzinfo=ET)).total_seconds() / 60
    assert elapsed <= 10, f"the loop ran {elapsed} minutes, past its 10-minute budget"
    stops = [ln for ln in log.lines if ln.startswith("NITRO loop stop:")]
    assert len(stops) == 1, f"expected one clear stop line, got {log.lines}"
    assert "budget" in stops[0] and "session minutes covered" in stops[0]
    assert state["last_run"]["reached_cutoff"] is False
    assert "open" in stops[0] and "trades booked" in stops[0]
    assert lane_paths["STATE_PATH"].exists(), "an early stop must still save state"
    assert lane_paths["SUMMARY_PATH"].exists(), "an early stop must still write the line"
    assert lane_paths["SUMMARY_PATH"].read_text().startswith(
        f"{clock.now:%Y-%m-%d} | paper | NITRO-measure")


def test_the_loop_reaches_the_cutoff_when_the_budget_allows(lane_paths, monkeypatch):
    clock = Clock(datetime(2026, 12, 4, 12, 58, tzinfo=ET))
    log = Log()
    monkeypatch.setattr(lane, "poll_once",
                        lambda cfg, state, now=None, log=None, write=True: state)
    lane.save({**lane._fresh(lane._conf(CFG)), "day": DAY}, lane_paths["STATE_PATH"])

    state = lane.loop(CFG, log=log, interval=1.0, now_fn=clock,
                      max_minutes=50.0, sleep_fn=clock.sleep)

    assert state["last_run"]["reached_cutoff"] is True
    assert any("reached the 13:00 ET cutoff" in ln for ln in log.lines)


def test_the_run_budget_always_sits_below_the_job_limit():
    """No scheduled run can be killed: the loop exits before the runner limit."""
    text = Path(".github/workflows/nitro_crt.yml").read_text()
    timeout = int(re.search(r"timeout-minutes:\s*(\d+)", text).group(1))
    budget = float(re.search(r"--max-minutes\s+([\d.]+)", text).group(1))
    assert budget + 5 <= timeout, (
        f"loop budget {budget}m leaves no room inside the {timeout}m job limit")
    assert "cancel-in-progress: false" in text
