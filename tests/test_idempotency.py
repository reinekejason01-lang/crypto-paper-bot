"""Running twice on the same day must not double an order or a curve row."""

from __future__ import annotations

import bot
from conftest import all_orders, make_bars


def test_second_run_on_same_bar_sends_no_second_order(env, market, cfg, log):
    market()

    assert bot.cycle(cfg, log, dry_run=False) == 0
    assert len(all_orders()) == 1

    # Same day, same closed bar: the book still holds it, so no second entry.
    assert bot.cycle(cfg, log, dry_run=False) == 0
    assert len(all_orders()) == 1, f"duplicate order on second run: {all_orders()}"
    assert sum("ENTRY BTC/USD o" in line for line in log.lines) == 1


def test_processed_bar_is_never_bought_twice(env, market, cfg, log):
    """The anti-double-order guard: flat again, same bar -> no new order."""
    market()
    bot.cycle(cfg, log, dry_run=False)
    assert len(all_orders()) == 1

    # Simulate the position having been closed by a stop between runs.
    state = bot.load_state(bot.STATE_PATH)
    state["positions"] = {"BTC/USD": {"qty": 0.0, "stop": 0.0}}
    bot.save_state(bot.STATE_PATH, state)

    log2 = bot.Logger("second")
    bot.cycle(cfg, log2, dry_run=False)

    assert len(all_orders()) == 1, "the same signal bar must not be traded twice"
    assert any("already processed" in line for line in log2.lines)


def test_curve_has_one_row_per_day(env, market, cfg, log):
    market()
    bot.cycle(cfg, log, dry_run=False)
    bot.cycle(cfg, log, dry_run=False)

    rows = (env / "paper" / "trend_equity.csv").read_text().strip().splitlines()
    assert len(rows) == 2, f"expected header + one day, got {len(rows)} lines: {rows}"


def test_record_daily_replaces_todays_row(tmp_path):
    path = tmp_path / "curve.csv"
    bot._record_daily(path, "2026-01-01", {"date": "2026-01-01", "equity": 1.0, "positions": 0})
    bot._record_daily(path, "2026-01-01", {"date": "2026-01-01", "equity": 2.0, "positions": 1})
    bot._record_daily(path, "2026-01-02", {"date": "2026-01-02", "equity": 3.0, "positions": 0})

    lines = path.read_text().strip().splitlines()
    assert len(lines) == 3            # header + two days
    assert lines[1].endswith("2.0,1")  # today's row was replaced, not appended
    assert "2026-01-02" in lines[2]
