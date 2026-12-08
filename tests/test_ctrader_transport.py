"""The demo guard, the credential boundary and the protected-order sequence.

No socket is opened. The transport's ``request`` is replaced, so what is checked
is exactly what the class would put on the wire and what it does with the reply:
the payload it sends, the amend when the broker drops the stop, the close when
the amend does not land, and the refusals for a live host or another account.
"""

from __future__ import annotations

import pytest

import ctrader_transport as transport_mod

DEMO = transport_mod.DEMO_ACCOUNT_ID


class FakeTransport(transport_mod.Transport):
    """A transport whose broker replies are scripted."""

    def __init__(self, replies: dict):
        super().__init__("client-id-value", "client-secret-value",
                         refresh_token="refresh-token-value")
        self.replies = replies
        self.sent: list[tuple[int, dict]] = []

    def request(self, payload_type, fields, expect, timeout=None):
        self.sent.append((payload_type, fields))
        reply = self.replies.get(payload_type)
        if isinstance(reply, Exception):
            raise reply
        return reply if reply is not None else {}


def protected_reply(**over):
    position = {"positionId": 7, "price": 25_000.5, "stopLoss": 24_987.5,
                "takeProfit": 25_018.75, "tradeData": {"volume": 10_000}}
    position.update(over)
    return {"executionType": 3, "position": position}


# --------------------------------------------------------------------------- #
# the demo guard
# --------------------------------------------------------------------------- #

def test_a_live_host_is_refused_at_construction():
    with pytest.raises(transport_mod.DemoOnlyRefusal):
        transport_mod.Transport("id", "secret", refresh_token="r",
                                host="live.ctraderapi.com")


def test_a_live_host_is_refused_even_if_the_attribute_is_changed_later():
    tx = transport_mod.Transport("id", "secret", refresh_token="r")
    tx.host = "live.ctraderapi.com"
    with pytest.raises(transport_mod.DemoOnlyRefusal):
        tx.place_protected(side="long", volume=100, entry=25_000.0, stop=24_990.0,
                           target=25_015.0, symbol={"symbolId": 42})


def test_any_account_but_the_demo_account_is_refused():
    with pytest.raises(transport_mod.DemoOnlyRefusal):
        transport_mod.Transport("id", "secret", refresh_token="r", account_id=12345)


def test_an_order_addressed_to_another_account_is_refused():
    tx = FakeTransport({2106: protected_reply()})
    with pytest.raises(transport_mod.DemoOnlyRefusal):
        tx.new_market_order({"ctidTraderAccountId": 12345, "symbolId": 42,
                             "orderType": 1, "tradeSide": 1, "volume": 100})


def test_a_close_is_refused_when_the_object_has_been_repointed():
    tx = FakeTransport({2111: {}})
    tx.account_id = 999
    with pytest.raises(transport_mod.DemoOnlyRefusal):
        tx.close_position(7, 10_000)


# --------------------------------------------------------------------------- #
# credentials
# --------------------------------------------------------------------------- #

def test_missing_secrets_are_named_not_printed():
    with pytest.raises(transport_mod.CtraderError) as err:
        transport_mod.from_env(env={"CTRADER_CLIENT_ID": "present"})
    message = str(err.value)
    assert "CTRADER_CLIENT_SECRET" in message
    assert "CTRADER_REFRESH_TOKEN" in message
    assert "present" not in message


def test_the_repr_carries_no_credential():
    tx = transport_mod.Transport("client-id-value", "client-secret-value",
                                 refresh_token="refresh-token-value")
    text = repr(tx) + str(tx)
    assert "client-secret-value" not in text
    assert "refresh-token-value" not in text
    assert "client-id-value" not in text


# --------------------------------------------------------------------------- #
# the order and its protection
# --------------------------------------------------------------------------- #

def test_a_market_order_is_placed_with_relative_protection():
    tx = FakeTransport({2106: protected_reply()})
    placed = tx.place_protected(side="long", volume=10_000, entry=25_000.0,
                                stop=24_987.5, target=25_018.75,
                                symbol={"symbolId": 42}, comment="nitro-ny")
    payload_type, fields = tx.sent[0]
    assert payload_type == 2106
    assert fields["tradeSide"] == 1
    assert fields["volume"] == 10_000
    assert fields["relativeStopLoss"] == 1_250_000
    assert fields["relativeTakeProfit"] == 1_875_000
    assert placed["position_id"] == 7
    assert placed["stop_loss"] == 24_987.5


def test_a_short_order_carries_the_sell_side():
    tx = FakeTransport({2106: protected_reply(stopLoss=25_012.5, takeProfit=24_981.25)})
    tx.place_protected(side="short", volume=10_000, entry=25_000.0, stop=25_012.5,
                       target=24_981.25, symbol={"symbolId": 42})
    assert tx.sent[0][1]["tradeSide"] == 2


def test_a_rejected_order_is_an_error_not_an_open_position():
    tx = FakeTransport({2106: {"executionType": 7, "errorCode": "TRADING_BAD_STOPS"}})
    with pytest.raises(transport_mod.CtraderError, match="TRADING_BAD_STOPS"):
        tx.place_protected(side="long", volume=10_000, entry=25_000.0, stop=24_987.5,
                           target=25_018.75, symbol={"symbolId": 42})
    assert [pt for pt, _ in tx.sent] == [2106]      # no amend, no phantom position


def test_a_position_that_comes_back_unprotected_is_amended():
    tx = FakeTransport({2106: protected_reply(stopLoss=0.0, takeProfit=0.0),
                        2110: protected_reply()})
    placed = tx.place_protected(side="long", volume=10_000, entry=25_000.0,
                                stop=24_987.5, target=25_018.75,
                                symbol={"symbolId": 42})
    assert [pt for pt, _ in tx.sent] == [2106, 2110]
    assert tx.sent[1][1]["stopLoss"] == 24_987.5
    assert placed["amended"] is True
    assert placed["stop_loss"] == 24_987.5


def test_a_position_that_still_has_no_stop_is_closed_instead_of_kept():
    tx = FakeTransport({2106: protected_reply(stopLoss=0.0, takeProfit=0.0),
                        2110: protected_reply(stopLoss=0.0, takeProfit=0.0),
                        2111: {"executionType": 3}})
    with pytest.raises(transport_mod.CtraderError, match="unprotected"):
        tx.place_protected(side="long", volume=10_000, entry=25_000.0, stop=24_987.5,
                           target=25_018.75, symbol={"symbolId": 42})
    assert [pt for pt, _ in tx.sent] == [2106, 2110, 2111]
    assert tx.sent[2][1]["positionId"] == 7


# --------------------------------------------------------------------------- #
# symbols and bars
# --------------------------------------------------------------------------- #

def test_the_symbol_is_found_by_the_brokers_own_name():
    tx = FakeTransport({2114: {"symbol": [
        {"symbolId": 4, "symbolName": "US500"},
        {"symbolId": 5, "symbolName": "USTEC", "enabled": True}]},
        2116: {"symbol": [{"symbolId": 5, "symbolName": "USTEC", "digits": 1,
                           "minVolume": 10, "stepVolume": 1, "lotSize": 100}]}})
    info = tx.find_symbol(["US100", "NAS100", "USTEC"])
    assert info["symbolId"] == 5
    assert info["minVolume"] == 10 and info["stepVolume"] == 1
    assert tx.sent[-1][1]["symbolId"] == [5]


def test_a_symbol_that_is_not_on_the_account_is_a_refusal_naming_the_near_misses():
    tx = FakeTransport({2114: {"symbol": [{"symbolId": 5, "symbolName": "USTEC"}]}})
    with pytest.raises(transport_mod.CtraderError) as err:
        tx.find_symbol(["US100"])
    assert "USTEC" in str(err.value)


def test_trendbars_are_rebuilt_from_the_low_and_the_deltas():
    tx = FakeTransport({2137: {"trendbar": [
        {"low": 2_500_000_000, "deltaOpen": 0, "deltaClose": 1_000, "deltaHigh": 5_000,
         "volume": 9, "utcTimestampInMinutes": 29_000_000}]}})
    bars = tx.trendbars(5, 1, count=10)
    assert bars[0]["low"] == pytest.approx(25_000.0)
    assert bars[0]["high"] == pytest.approx(25_000.05)
    assert bars[0]["close"] == pytest.approx(25_000.01)


def test_a_spot_event_without_both_sides_is_not_a_quote():
    assert transport_mod.Transport.quote_from_event({"bid": 2_500_000_000}) is None
    quote = transport_mod.Transport.quote_from_event(
        {"bid": 2_500_000_000, "ask": 2_500_100_000, "timestamp": 1})
    assert quote["bid"] == pytest.approx(25_000.0)
    assert quote["ask"] == pytest.approx(25_001.0)
