"""Order construction: the side, the stop, the target and the size, without a broker.

These are the numbers that decide how much money a wrong guess costs, so each
one is pinned to a value rather than a shape: the enum the order carries, which
side of the entry the stop sits on, the volume that 1% of a 50,000 account buys
at a given stop distance, and the refusal when the symbol's minimum lot is bigger
than the risk allows.
"""

from __future__ import annotations

import pytest

import ctrader_orders as orders
import ctrader_proto as proto

#: What Pepperstone's US100 looks like on cTrader: 1 lot = 1 unit, minimum trade
#: 0.10 lots, step 0.01, one decimal. The lane reads these at runtime; the test
#: uses them so a wrong step cannot slip through.
US100 = {"symbolId": 42, "digits": 1, "minVolume": 10, "stepVolume": 1,
         "maxVolume": 100_000, "lotSize": 100}


def test_one_percent_of_fifty_thousand_at_a_five_point_stop():
    # 500 risk / 5 points = 100 units = 10,000 in 1/100 units
    size = orders.size_volume(500.0, 25_000.0, 24_995.0, US100)
    assert size == {"ok": True, "volume": 10_000, "units": 100.0}


def test_volume_is_floored_to_the_symbol_step_never_rounded_up():
    # 500 / 3 = 166.67 units = 16,666.7 -> step 10 -> 16,660 (0.06 units less risk)
    size = orders.size_volume(500.0, 25_000.0, 24_997.0,
                              {**US100, "stepVolume": 10})
    assert size["volume"] == 16_660
    assert size["units"] == pytest.approx(166.6)


def test_a_volume_under_the_minimum_is_refused_not_bumped():
    size = orders.size_volume(500.0, 25_000.0, 24_800.0,
                              {**US100, "minVolume": 500})
    assert size["ok"] is False
    assert "under the symbol minimum" in size["why"]


def test_a_zero_stop_distance_is_refused():
    assert orders.size_volume(500.0, 25_000.0, 25_000.0, US100)["ok"] is False


def test_a_long_carries_a_stop_below_and_a_target_above():
    payload = orders.build_market_order(
        side="long", volume=10_000, entry=25_000.0, stop=24_987.5, target=25_018.75,
        account_id=5385798, symbol_id=42, comment="nitro-ny")
    assert payload["tradeSide"] == proto.TRADE_SIDE_BUY == 1
    assert payload["orderType"] == proto.ORDER_TYPE_MARKET == 1
    assert payload["timeInForce"] == proto.TIME_IN_FORCE_IOC == 3
    assert payload["ctidTraderAccountId"] == 5385798
    assert payload["symbolId"] == 42
    assert payload["volume"] == 10_000
    # distances in 1/100000 of a price unit, not prices and not points
    assert payload["relativeStopLoss"] == 1_250_000
    assert payload["relativeTakeProfit"] == 1_875_000


def test_a_short_carries_its_protection_mirrored():
    payload = orders.build_market_order(
        side="short", volume=250, entry=25_000.0, stop=25_012.5, target=24_981.25,
        account_id=5385798, symbol_id=42)
    assert payload["tradeSide"] == proto.TRADE_SIDE_SELL == 2
    assert payload["relativeStopLoss"] == 1_250_000
    assert payload["relativeTakeProfit"] == 1_875_000


def test_a_long_whose_stop_is_above_the_entry_is_refused():
    with pytest.raises(orders.OrderRefused):
        orders.build_market_order(side="long", volume=100, entry=25_000.0,
                                  stop=25_010.0, target=25_020.0,
                                  account_id=5385798, symbol_id=42)


def test_a_short_whose_stop_is_below_the_entry_is_refused():
    with pytest.raises(orders.OrderRefused):
        orders.build_market_order(side="short", volume=100, entry=25_000.0,
                                  stop=24_990.0, target=24_980.0,
                                  account_id=5385798, symbol_id=42)


def test_a_long_whose_target_is_behind_the_entry_is_refused():
    with pytest.raises(orders.OrderRefused):
        orders.build_market_order(side="long", volume=100, entry=25_000.0,
                                  stop=24_990.0, target=24_995.0,
                                  account_id=5385798, symbol_id=42)


def test_a_non_positive_volume_is_refused():
    with pytest.raises(orders.OrderRefused):
        orders.build_market_order(side="long", volume=0, entry=25_000.0,
                                  stop=24_990.0, target=25_020.0,
                                  account_id=5385798, symbol_id=42)


def test_protection_is_recognised_as_missing_until_both_prices_are_there():
    assert orders.is_protected({}) is False
    assert orders.is_protected({"stop_loss": 24_990.0}) is False
    assert orders.is_protected({"stop_loss": 0.0, "take_profit": 25_020.0}) is False
    assert orders.is_protected({"stop_loss": 24_990.0, "take_profit": 25_020.0}) is True


def test_the_order_survives_a_serialise_and_parse_round_trip():
    payload = orders.build_market_order(
        side="short", volume=250, entry=25_000.0, stop=25_012.5, target=24_981.25,
        account_id=5385798, symbol_id=42)
    assert proto.decode(2106, proto.encode(2106, payload)) == payload
