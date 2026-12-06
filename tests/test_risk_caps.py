"""The 3% daily loss limit must block new entries and reset the next day."""

from __future__ import annotations

import json

import bot


def _seed_state(path, day, day_start, tripped=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "version": bot.STATE_VERSION, "day": day, "day_start_equity": day_start,
        "kill_switch_tripped": tripped, "halted_reason": None,
        "positions": {}, "last_bar": {}, "pending": {}, "closed_trades": [], "errors": [],
    }))


def test_breach_blocks_new_entries(env, market, cfg, log):
    today = bot._now().date().isoformat()
    _seed_state(bot.STATE_PATH, today, 100_000.0)
    market()
    bot.FakeClient.default_equity = "96000"     # 4% down -> past the 3% limit

    rc = bot.cycle(cfg, log, dry_run=False)

    state = bot.load_state(bot.STATE_PATH)
    client = bot.FakeClient.last
    assert state["kill_switch_tripped"] is True
    assert state["halted_reason"] and "daily loss limit" in state["halted_reason"]
    assert client.orders == [], f"no order may be sent after the limit: {client.orders}"
    assert any("KILL SWITCH ACTIVE" in line for line in log.lines)
    assert rc == 0


def test_limit_resets_on_a_new_day(env, market, cfg, log):
    _seed_state(bot.STATE_PATH, "2020-01-01", 50_000.0, tripped=True)
    market()
    bot.FakeClient.default_equity = "96000"

    bot.cycle(cfg, log, dry_run=False)

    state = bot.load_state(bot.STATE_PATH)
    client = bot.FakeClient.last
    assert state["kill_switch_tripped"] is False
    assert state["day_start_equity"] == 96_000.0      # rebased to today's equity
    assert len(client.orders) == 1                     # entries allowed again


def test_small_loss_does_not_trip(env, market, cfg, log):
    today = bot._now().date().isoformat()
    _seed_state(bot.STATE_PATH, today, 100_000.0)
    market()
    bot.FakeClient.default_equity = "98000"          # 2% down, inside the limit

    bot.cycle(cfg, log, dry_run=False)

    assert bot.load_state(bot.STATE_PATH)["kill_switch_tripped"] is False
    assert len(bot.FakeClient.last.orders) == 1
