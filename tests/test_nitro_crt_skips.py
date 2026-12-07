"""Skip telemetry: what a refusal keeps, and proof that it changed nothing.

The point of these tests is not that a log line exists. It is that the lane can
now keep the levels of every setup it declines without moving a single decision
by one tick. Two of them do that work:

* ``test_the_planner_still_decides_exactly_what_it_decided_before`` replays
  twelve frozen sessions through the planner and compares the trades -- and the
  skip codes -- against output captured from the shipped code before the
  telemetry was added. Any change to an entry, stop, target or filter turns it
  red.
* ``test_writing_the_skip_log_cannot_change_the_plan`` writes the log and
  re-plans, and requires the two decisions to be identical objects.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

import nitro_crt as nitro
import nitro_crt_lane as lane

ET = ZoneInfo("America/New_York")
DAY = date(2026, 12, 4)
GOLDEN = Path(__file__).resolve().parent / "fixtures" / "nitro_plan_golden.json"


def frame(rows: list[tuple[float, float, float, float]],
          start: str = "2026-12-04 09:30") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(rows), freq="1min", tz=ET)
    return pd.DataFrame({"open": [r[0] for r in rows], "high": [r[1] for r in rows],
                         "low": [r[2] for r in rows], "close": [r[3] for r in rows],
                         "volume": 1_000.0}, index=idx)


def hourly(rows: list[tuple[float, float, float, float]],
           start: str = "2026-12-04 02:00") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(rows), freq="1h", tz=ET)
    return pd.DataFrame({"open": [r[0] for r in rows], "high": [r[1] for r in rows],
                         "low": [r[2] for r in rows], "close": [r[3] for r in rows],
                         "volume": 1_000.0}, index=idx)


NO_CHOP = {"chop": {"bars": 20, "flip_bars": 30, "wick_ratio": 1.01, "body_ratio": 0.0}}
SKIP_ONLY = {"no_bias_policy": "SKIP", **NO_CHOP}


def session_bars() -> pd.DataFrame:
    """C1 09:30-09:45 wide, C2 sweeps its low, C3 breaks C2's high and runs to TP."""
    rows = [(100, 100.1, 99.9, 100)] * 15
    rows[6] = (100, 102.0, 100.0, 101.0)
    rows[8] = (100, 100.4, 99.0, 99.4)
    rows += [(101, 101.2, 100.6, 101.0)] * 14 + [(101, 101.5, 98.5, 100.5)]
    rows += [(100.5, 100.8, 100.4, 100.6),
             (100.6, 101.0, 100.5, 100.7),
             (100.7, 101.6, 100.6, 101.6),
             (101.6, 102.1, 101.5, 102.0),
             (102.0, 102.2, 101.9, 102.1)]
    return frame(rows)


def bear_context() -> pd.DataFrame:
    """A pivot high at 05:00, swept and rejected down by the 08:00 bar.

    The sweep has to close before 09:30, or the session starts with no bias at
    all and the lane refuses every setup on that ground instead.
    """
    rows = [(100, 101, 100.5, 100.5)] * 3        # 02:00, 03:00, 04:00
    rows += [(100, 102.5, 100.5, 101.8),          # 05:00 pivot high = 102.5
             (101.8, 102.0, 100.8, 101.0),        # 06:00
             (101.0, 101.5, 100.7, 101.2),        # 07:00
             (102.5, 103.0, 100.2, 100.3)]        # 08:00 sweeps 102.5, closes hard down
    return hourly(rows)


# --------------------------------------------------------------------------- #
# the equivalence proof
# --------------------------------------------------------------------------- #

def make_case(seed: int) -> tuple[pd.DataFrame, pd.DataFrame, date]:
    """The exact generator the golden fixture was captured with.

    Copied verbatim so the comparison is against the shipped planner's own
    output, not against a re-description of it.
    """
    rng = np.random.default_rng(seed)
    day = date(2026, 11, 2) + timedelta(days=int(seed % 20))
    h0 = pd.Timestamp(day, tz=ET) - pd.Timedelta(hours=40)
    px = 100.0 + rng.normal(0, 0.4)
    hrows = []
    for _ in range(40):
        drift = rng.normal(0, 0.35)
        o = px
        c = px + drift
        hi = max(o, c) + abs(rng.normal(0, 0.25))
        lo = min(o, c) - abs(rng.normal(0, 0.25))
        hrows.append((o, hi, lo, c))
        px = c
    h1 = pd.DataFrame(hrows, columns=["open", "high", "low", "close"],
                      index=pd.date_range(h0, periods=40, freq="1h", tz=ET))
    h1["volume"] = 1000.0
    rows, mu = [], rng.normal(0, 0.03)
    for i in range(210):
        if i % 37 == 0:
            mu = rng.normal(0, 0.06)
        o = px
        c = px + mu + rng.normal(0, 0.05)
        hi = max(o, c) + abs(rng.normal(0, 0.03))
        lo = min(o, c) - abs(rng.normal(0, 0.03))
        rows.append((o, hi, lo, c))
        px = c
    m1 = pd.DataFrame(rows, columns=["open", "high", "low", "close"],
                      index=pd.date_range(pd.Timestamp(day, tz=ET) + pd.Timedelta(hours=9, minutes=30),
                                          periods=210, freq="1min", tz=ET))
    m1["volume"] = 1000.0
    return m1, h1, day


def _shape(decision: nitro.Decision) -> dict:
    return {
        "bias": {"state": decision.bias.get("state"), "why": decision.bias.get("why")},
        "trades": [{k: (str(v) if isinstance(v, pd.Timestamp) else v) for k, v in t.items()}
                   for t in decision.trades],
        "skips": [[s["code"], s["why"], s.get("tf"), s.get("side")] for s in decision.skips],
    }


def test_the_planner_still_decides_exactly_what_it_decided_before():
    golden = json.loads(GOLDEN.read_text())
    for case in golden["cases"]:
        m1, h1, day = make_case(case["seed"])
        now = _shape(nitro.plan_session(m1, h1, day, golden["cfg"]))
        assert now["trades"] == case["trades"], f"trade moved at seed {case['seed']}"
        assert now["skips"] == case["skips"], f"skip moved at seed {case['seed']}"
        assert now["bias"] == case["bias"]


def test_the_golden_fixture_actually_contains_trades_and_skips():
    """A fixture of twelve empty sessions would prove nothing."""
    golden = json.loads(GOLDEN.read_text())
    assert sum(len(c["trades"]) for c in golden["cases"]) >= 5
    assert any(s[0] == "wrong direction" for c in golden["cases"] for s in c["skips"])


# --------------------------------------------------------------------------- #
# what a refusal now keeps
# --------------------------------------------------------------------------- #

def test_a_wrong_direction_skip_keeps_the_levels_it_threw_away():
    decision = nitro.plan_session(session_bars(), bear_context(), DAY, SKIP_ONLY)
    assert decision.trades == [], "the bias gate must still refuse this trade"
    wrong = [s for s in decision.skips if s["code"] == "wrong direction"]
    assert wrong, [s["code"] for s in decision.skips]
    s = wrong[0]
    assert s["side"] == "long" and s["bias"] == "BEAR"
    assert s["level"] and s["tp"] and s["entry"] and s["stop"] and s["risk"]
    assert s["stop"] < s["entry"] < s["tp"], "a long's stop sits below its entry"
    assert s["risk_pct"] > 0
    assert s["c3_start"] and s["c3_end"]
    assert s["triggered"] is True, "this setup's candle 3 did break its level"


def test_the_tp_kept_for_a_skip_is_candle_ones_opposite_extreme():
    decision = nitro.plan_session(session_bars(), bear_context(), DAY, SKIP_ONLY)
    s = [x for x in decision.skips if x["code"] == "wrong direction"][0]
    assert s["tp"] == pytest.approx(102.0)      # C1 high, from session_bars()


def test_the_risk_kept_for_a_skip_is_still_one_and_a_half_r():
    decision = nitro.plan_session(session_bars(), bear_context(), DAY, SKIP_ONLY)
    s = [x for x in decision.skips if x["code"] == "wrong direction"][0]
    assert (s["tp"] - s["entry"]) / s["risk"] == pytest.approx(1.5, abs=0.02)


def test_a_setup_whose_candle_three_never_broke_is_logged_as_untriggered():
    bars = session_bars().copy()
    quiet = bars.index[32:37]
    bars.loc[quiet, ["open", "high", "low", "close"]] = [100.6, 100.8, 100.4, 100.7]
    decision = nitro.plan_session(bars, bear_context(), DAY, SKIP_ONLY)
    s = [x for x in decision.skips if x["code"] == "wrong direction"][0]
    assert s["triggered"] is False and s["entry"] == s["level"]


def test_a_skip_with_no_setup_carries_no_levels_to_mistake_for_a_trade():
    decision = nitro.plan_session(session_bars(), hourly([(100, 100.4, 99.8, 100.1)] * 8),
                                  DAY, SKIP_ONLY)
    assert any(s["code"] == "no bias" for s in decision.skips)
    assert all("level" not in s for s in decision.skips if s["code"] in ("no bias", "no setup"))


# --------------------------------------------------------------------------- #
# the log writer
# --------------------------------------------------------------------------- #

def _plan_with_skips() -> nitro.Decision:
    return nitro.plan_session(session_bars(), bear_context(), DAY, SKIP_ONLY)


def test_the_skip_log_writes_one_line_per_declined_setup(tmp_path):
    p = tmp_path / "nitro_skips.jsonl"
    plan = _plan_with_skips()
    n = lane._log_skips(plan, "QQQ", {"symbols": {"QQQ": "MNQ"}}, set(), path=p)
    assert n == len([s for s in plan.skips if "c3_start" in s]) == 1
    rec = json.loads(p.read_text().splitlines()[0])
    assert rec["market"] == "QQQ" and rec["futures"] == "MNQ"
    assert rec["reason"] == "wrong direction" and rec["setup_side"] == "long"
    assert rec["bias"] == "BEAR" and rec["c3_start"] and rec["entry"] and rec["tp"]


def test_the_same_setup_is_not_logged_twice_across_polls(tmp_path):
    p = tmp_path / "nitro_skips.jsonl"
    seen = lane._skip_keys(p)
    plan = _plan_with_skips()
    assert lane._log_skips(plan, "QQQ", {}, seen, path=p) == 1
    assert lane._log_skips(plan, "QQQ", {}, seen, path=p) == 0
    assert lane._log_skips(plan, "QQQ", {}, lane._skip_keys(p), path=p) == 0
    assert len(p.read_text().splitlines()) == 1


def test_a_new_session_is_not_suppressed_by_yesterdays_key(tmp_path):
    """The dedupe key carries the day, so tomorrow's identical setup is logged."""
    p = tmp_path / "nitro_skips.jsonl"
    seen = lane._skip_keys(p)
    lane._log_skips(_plan_with_skips(), "QQQ", {}, seen, path=p)
    skip = [s for s in _plan_with_skips().skips if "c3_start" in s][0]
    today = lane._skip_key(DAY, "QQQ", skip)
    tomorrow = lane._skip_key(date(2026, 12, 7), "QQQ", skip)
    assert today in seen and tomorrow not in seen


def test_writing_the_skip_log_cannot_change_the_plan(tmp_path):
    """The proof that this is logging: plan, log, plan again -- identical."""
    p = tmp_path / "nitro_skips.jsonl"
    first = _plan_with_skips()
    lane._log_skips(first, "QQQ", {}, set(), path=p)
    second = _plan_with_skips()
    assert _shape(second) == _shape(first)
    assert second.trades == []


def test_the_skip_log_is_json_lines_a_reader_can_parse(tmp_path):
    p = tmp_path / "nitro_skips.jsonl"
    lane._log_skips(_plan_with_skips(), "SPY", {}, set(), path=p)
    for line in p.read_text().splitlines():
        rec = json.loads(line)
        assert set(rec) >= {"day", "market", "timeframe", "bias", "setup_side", "reason",
                            "entry", "stop", "tp", "c3_start", "c3_end", "triggered"}


def test_the_review_charges_cost_against_the_trades_own_risk():
    """A tight stop pays more R for the same spread -- the review must say so."""
    from research import nitro_skip_review as review
    session = session_bars()
    flat = pd.Timestamp("2026-12-04 13:00", tz=ET)
    import cost_model
    row = review.grade(100.0, 99.0, 101.5, "long", session.index[20], session, flat, 1.0)
    assert row["cost_r_64"] == pytest.approx(0.64, abs=0.005)
    # the level is whatever the model defaults to now, not a number frozen in the test
    default = cost_model.DEFAULT_ROUND_TRIP_BPS
    assert row[f"cost_r_{default:g}"] == pytest.approx(0.64 * default / 64.0, abs=0.002)
    assert row["net_r_0"] == row["gross_r"]


def test_the_review_measures_the_rules_the_lane_actually_runs():
    from research import nitro_skip_review as review
    rules = review.live_rules()
    assert rules.get("min_stop_pct") == 0.25, "the lane runs the 0.25% floor"
    assert rules.get("no_bias_policy") == "SKIP"
    assert rules.get("target_r") == 1.5


def test_an_unwritable_path_does_not_raise_into_the_lane(tmp_path):
    blocked = tmp_path / "nope" / "nitro_skips.jsonl"
    blocked.parent.mkdir()
    (blocked.parent / "nitro_skips.jsonl").mkdir()      # a directory where a file goes
    assert lane._log_skips(_plan_with_skips(), "QQQ", {}, set(), path=blocked) == 0
