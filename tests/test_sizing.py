"""Position sizing: 1% risk per trade, 25% cap, max_open_positions honoured."""

from __future__ import annotations

import pytest

import bot


def test_one_percent_risk_and_stop_distance():
    cfg = {"risk_per_trade_pct": 1.0, "max_position_pct": 25.0}
    notional, stop = bot.size_position(100_000.0, 50_000.0, 1_000.0, 2.5, cfg)

    # stop distance = 2.5 * 1000 = 2500; risk budget = 1% of 100k = 1000
    # qty = 1000 / 2500 = 0.4  -> notional = 0.4 * 50,000 = 20,000
    assert notional == pytest.approx(20_000.0)
    assert stop == pytest.approx(47_500.0)

    qty = notional / 50_000.0
    assert qty * (50_000.0 - stop) == pytest.approx(1_000.0)   # exactly 1% at the stop


def test_position_cap_binds_when_risk_would_be_larger():
    cfg = {"risk_per_trade_pct": 1.0, "max_position_pct": 25.0}
    # tiny ATR -> huge risk-based size; the 25% cap must win
    notional, stop = bot.size_position(100_000.0, 50_000.0, 100.0, 2.5, cfg)
    assert notional == pytest.approx(25_000.0)
    assert notional / 100_000.0 == pytest.approx(0.25)


def test_risk_scales_with_equity():
    cfg = {"risk_per_trade_pct": 1.0, "max_position_pct": 25.0}
    a, _ = bot.size_position(100_000.0, 50_000.0, 1_000.0, 2.5, cfg)
    b, _ = bot.size_position(50_000.0, 50_000.0, 1_000.0, 2.5, cfg)
    assert b == pytest.approx(a / 2.0)


def test_degenerate_inputs_size_zero():
    cfg = {"risk_per_trade_pct": 1.0, "max_position_pct": 25.0}
    assert bot.size_position(100_000.0, 0.0, 1_000.0, 2.5, cfg) == (0.0, 0.0)
    assert bot.size_position(100_000.0, 50_000.0, 0.0, 2.5, cfg) == (0.0, 0.0)


def test_max_open_positions_is_honoured(env, market, cfg, log):
    cfg = dict(cfg, symbols=["BTC/USD", "ETH/USD"], max_open_positions=1)
    market()

    rc = bot.cycle(cfg, log, dry_run=False)

    client = bot.FakeClient.last
    assert rc == 0
    assert len(client.orders) == 1, f"expected exactly one entry, got {client.orders}"
    assert len(bot.load_state(bot.STATE_PATH)["positions"]) == 1
    assert any("max_open_positions=1" in line for line in log.lines)
