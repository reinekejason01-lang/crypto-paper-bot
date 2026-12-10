"""A day whose session never opened must leave a record.

On 2026-12-09 the NITRO job was started by hand 45 minutes after the open. The
lane stood down for the whole session, never opened the day, and the day then
had no entry in state at all: it looked like a lost save. These tests pin the
fix -- the day is recorded with its reason, and the day marker stays where it
was, so a late job still cannot trade a session it never opened.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import nitro_crt_lane as lane

ET = ZoneInfo("America/New_York")
LATE = datetime(2026, 12, 4, 10, 15, tzinfo=ET)


def test_a_day_the_lane_never_opened_is_recorded():
    state = lane.poll_once({"nitro": {"symbols": {"QQQ": "MNQ"}}}, now=LATE, write=False)
    assert state["no_session"]["2026-12-04"] == (
        "late start (45m after the open) -- standing down")


def test_the_day_marker_does_not_move_on_a_stand_down():
    state = lane.poll_once({"nitro": {"symbols": {"QQQ": "MNQ"}}}, now=LATE, write=False)
    assert state["day"] != "2026-12-04"
    conf = lane._conf({"nitro": {}})
    assert lane._session_state(conf, datetime(2026, 12, 4, 11, 0, tzinfo=ET), state)[0] is False


def test_a_finished_day_is_not_recorded_as_missing():
    state = lane.poll_once({"nitro": {}}, state={"day": "2026-12-04"},
                           now=datetime(2026, 12, 4, 13, 30, tzinfo=ET), write=False)
    assert "session over" in state["last_line"]
    assert state["no_session"] == {}


def test_a_weekend_is_not_a_missing_session():
    state = lane.poll_once({"nitro": {}}, now=datetime(2026, 12, 5, 9, 40, tzinfo=ET),
                           write=False)
    assert "weekend" in state["last_line"]
    assert "2026-12-05" not in state.get("no_session", {})
