"""Fees are charged once per side -- never doubled.

This is the regression test for the bug found in the research harness, where a
"round trip" cost was applied to each leg and therefore twice per trade.
"""

from __future__ import annotations

import pytest

import bot
from conftest import make_bars

PARAMS = {"fast": 12, "slow": 26, "trend_n": 200, "atr_n": 14, "stop_atr": 2.5}


def test_cost_helper_charges_one_side_only():
    costs = bot.Costs(fee_bps=20.0, slip_bps=5.0)
    # 20 bps of 10,000 = 20.0, NOT 40.0
    assert bot._cost(10_000.0, costs) == pytest.approx(20.0)


def _run(fee_bps: float):
    data = {"BTC/USD": make_bars(n=600, drift=0.01)}
    costs = bot.Costs(fee_bps=fee_bps, slip_bps=0.0, initial_equity=100_000.0,
                      risk_pct=1.0, max_position_pct=25.0, max_positions=2,
                      min_notional=25.0, bars_per_year=365)
    return bot.run_backtest(data, "trend_ema", PARAMS, costs)


def test_round_trip_charges_exactly_two_sides():
    free, charged = _run(0.0), _run(20.0)
    assert free.trades >= 1 and charged.trades >= 1

    # The first trade is identical in both runs (same equity, same size), so the
    # only difference can be the fees on its entry and exit.
    a, b = free.trade_log[0], charged.trade_log[0]
    assert a["qty"] == pytest.approx(b["qty"])
    entry_notional = a["qty"] * a["entry_price"]
    exit_notional = a["qty"] * a["exit_price"]
    expected_fee = 0.0020 * (entry_notional + exit_notional)      # 2 legs x 20 bps

    assert b["pnl"] == pytest.approx(a["pnl"] - expected_fee, abs=0.02)
    # and specifically NOT double that
    assert abs((a["pnl"] - b["pnl"]) - 2 * expected_fee) > 0.01
