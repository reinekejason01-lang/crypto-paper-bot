"""The Nitro lane's summary line: one bot line, one lane segment, never stacking.

The lane's segment text contains " | ", so an older trailing-only strip left the
earlier copies behind. These tests pin the whole-segment replacement, and pin
that the line carries the date of the run rather than the date it replaced:
the checked-in line was four days stale and nobody could tell whether the bot
had traded today.
"""

from __future__ import annotations

import pytest

import nitro_crt_lane as lane

BOT_LINE = "2026-12-07 | ROT +0.00% MTD DD 0.0% | TREND +0.00% MTD DD 0.0% flat | paper"


@pytest.fixture
def summary_path(tmp_path, monkeypatch):
    path = tmp_path / "paper" / "summary.txt"
    monkeypatch.setattr(lane, "SUMMARY_PATH", path)
    return path


def _today() -> str:
    return f"{lane._now_et():%Y-%m-%d}"


def test_five_writes_leave_one_lane_segment_with_the_newest_numbers(summary_path):
    summary_path.parent.mkdir(parents=True)
    summary_path.write_text(BOT_LINE + "\n")
    for n in range(5):
        lane._write_line(f"NITRO-measure 0 trades +0.00% (bias BEAR) | today no trade | {n} skips: no setup")
    text = summary_path.read_text()
    assert text.count("NITRO-measure") == 1
    assert "4 skips: no setup" in text
    assert "0 skips: no setup" not in text
    assert text.startswith(f"{_today()} | ROT +0.00% MTD DD 0.0% | TREND +0.00% MTD DD 0.0% flat | paper | NITRO-measure")
    assert text.endswith("\n") and text.count("\n") == 1


def test_a_bloated_historical_line_is_cleaned_and_the_bot_prefix_survives(summary_path):
    summary_path.parent.mkdir(parents=True)
    bloated = " | ".join(
        [BOT_LINE] + [f"NITRO-measure 0 trades +0.00% | today no trade | {n} skips: wrong direction"
                      for n in (4, 8, 16, 29)])
    summary_path.write_text(bloated + "\n")
    lane._write_line("NITRO-measure 0 trades +0.00% | today no trade | 29 skips: wrong direction")
    text = summary_path.read_text()
    assert text.count("NITRO-measure") == 1
    assert text.startswith(f"{_today()} | ROT +0.00% MTD DD 0.0% | TREND +0.00% MTD DD 0.0% flat | paper | NITRO-measure")
    assert "16 skips" not in text


def test_the_old_date_is_replaced_with_todays(summary_path):
    """The bug: the previous run's date was carried forward, so the line aged."""
    summary_path.parent.mkdir(parents=True)
    summary_path.write_text(BOT_LINE + "\n")
    lane._write_line("NITRO-measure 0 trades +0.00% (bias NONE) | today no trade")
    text = summary_path.read_text()
    assert "2026-12-07" not in text
    assert text.startswith(f"{_today()} | ROT +0.00% MTD DD 0.0% | TREND +0.00% MTD DD 0.0% flat | paper | NITRO-measure")


def test_a_missing_file_yields_a_dated_paper_line(summary_path):
    assert not summary_path.exists()
    lane._write_line("NITRO-measure 0 trades +0.00% | today no trade | 4 skips: no setup")
    text = summary_path.read_text()
    assert text.startswith(f"{_today()} | paper | NITRO-measure")
    assert text.count("\n") == 1


def test_empty_text_writes_nothing(summary_path):
    lane._write_line("")
    assert not summary_path.exists()
    summary_path.parent.mkdir(parents=True)
    summary_path.write_text(BOT_LINE + "\n")
    lane._write_line("")
    assert summary_path.read_text() == BOT_LINE + "\n"
