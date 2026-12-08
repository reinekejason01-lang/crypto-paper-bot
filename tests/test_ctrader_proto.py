"""The wire format, pinned against Spotware's published protobuf.

A codec that only round-trips against itself proves nothing: a swapped field
number would survive it and then send a stop loss into the order-type slot on a
real connection. So one message is pinned to its exact bytes, the envelope and
frame are pinned to their documented shape, and the decoder is shown to skip
fields it does not know instead of guessing.
"""

from __future__ import annotations

import struct

import pytest

import ctrader_proto as proto


def varint(value: int) -> bytes:
    if value < 0:
        value += 1 << 64
    out = bytearray()
    while True:
        chunk = value & 0x7F
        value >>= 7
        if value:
            out.append(chunk | 0x80)
        else:
            out.append(chunk)
            return bytes(out)


def test_application_auth_serialises_to_the_documented_bytes():
    # field 1 varint 2100, field 2 "a", field 3 "b"
    assert proto.encode(2100, {"clientId": "a", "clientSecret": "b"}) == \
        b"\x08\xb4\x10\x12\x01a\x1a\x01b"


def test_new_order_round_trips_with_every_field_the_lane_sets():
    values = {"ctidTraderAccountId": 5385798, "symbolId": 42, "orderType": 1,
              "tradeSide": 1, "volume": 500, "timeInForce": 3,
              "relativeStopLoss": 12500, "relativeTakeProfit": 18750,
              "comment": "nitro-ny"}
    assert proto.decode(2106, proto.encode(2106, values)) == values


def test_a_stop_loss_is_not_written_into_another_field():
    body = proto.encode(2106, {"stopLoss": 24_900.5, "takeProfit": 25_100.25})
    assert proto.decode(2106, body) == {"stopLoss": 24_900.5, "takeProfit": 25_100.25}


def test_the_frame_prefix_is_a_big_endian_length():
    framed = proto.frame(2106, b"\x08\x01", "abc")
    assert framed[:4] == struct.pack("!I", len(framed) - 4)


def test_the_envelope_carries_type_payload_and_message_id():
    framed = proto.frame(2126, b"\x10\x01", "msg-1")
    messages, rest = proto.split(framed)
    assert rest == b""
    assert messages == [(2126, b"\x10\x01", "msg-1")]


def test_a_partial_frame_stays_in_the_buffer():
    framed = proto.frame(2131, b"\x08\x01", "m")
    messages, rest = proto.split(framed[:-2])
    assert messages == [] and rest == framed[:-2]
    messages, rest = proto.split(rest + framed[-2:])
    assert messages == [(2131, b"\x08\x01", "m")]


def test_unknown_fields_are_skipped_not_guessed():
    # field 7, varint 1 -- a field this lane does not model, between two it does
    body = b"\x08\xb4\x10" + b"\x38\x01" + b"\x12\x01a\x1a\x01b"
    assert proto.decode(2100, body) == {"clientId": "a", "clientSecret": "b"}


def test_a_negative_realised_profit_decodes_as_negative():
    detail = b"\x10" + varint(-500)                     # field 2: grossProfit
    deal = b"\x82\x01" + varint(len(detail)) + detail   # field 16: closePositionDetail
    event = b"\x32" + varint(len(deal)) + deal          # field 6: deal
    decoded = proto.decode(2126, event)
    assert decoded["deal"]["closePositionDetail"]["grossProfit"] == -500


def test_an_implausible_frame_length_is_refused():
    with pytest.raises(ValueError):
        proto.split(b"\xff\xff\xff\xff" + b"x")


def test_an_unsupported_payload_type_is_refused_not_sent():
    with pytest.raises(ValueError):
        proto.encode(9999, {})
