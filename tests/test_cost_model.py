"""The cost model is a parameter now, and these pin the numbers it must produce.

The one that matters most: whatever bps the report quotes, the engine must
charge exactly that. A cost model that quietly doubles, or that forgets the fee
term, is how 64 bps survived in a repo trading commission-free ETFs.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import cost_model
from execution import Costs

CONFIG = Path(__file__).resolve().parents[1] / "config.json"


def test_the_default_is_the_measured_figure_not_the_old_assumption():
    assert cost_model.DEFAULT_ROUND_TRIP_BPS == 4.0
    assert cost_model.DEFAULT_ROUND_TRIP_BPS != cost_model.STRESS_ROUND_TRIP_BPS


@pytest.mark.parametrize("bps", [1.0, 2.0, 4.0, 6.0, 10.0, 64.0])
def test_the_engine_charges_exactly_the_number_asked_for(bps):
    costs = cost_model.costs_for(bps)
    assert costs.round_trip_bps == pytest.approx(bps)
    assert costs.round_trip_cost(10_000.0) == pytest.approx(10_000.0 * bps / 10_000.0)


def test_the_old_sixty_four_is_still_reachable_and_is_the_same_number():
    legacy = Costs(fee_bps=25.0, slip_bps=5.0, spread_bps=4.0)
    assert cost_model.costs_for(64.0).round_trip_bps == legacy.round_trip_bps == 64.0


def test_the_sweep_covers_every_level_the_report_names():
    assert tuple(cost_model.SWEEP) == (1.0, 2.0, 4.0, 6.0, 10.0, 64.0)
    assert list(cost_model.SWEEP) == sorted(cost_model.SWEEP)


def test_a_negative_cost_is_refused_rather_than_credited():
    with pytest.raises(ValueError):
        cost_model.costs_for(-1.0)


def test_the_live_lane_config_charges_the_measured_round_trip():
    raw = json.loads(CONFIG.read_text())["nitro"]["costs"]
    costs = Costs(fee_bps=raw["fee_bps"], slip_bps=raw["slip_bps"],
                  spread_bps=raw["spread_bps"])
    assert costs.round_trip_bps == pytest.approx(cost_model.DEFAULT_ROUND_TRIP_BPS)
