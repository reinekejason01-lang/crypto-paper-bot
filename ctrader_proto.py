"""The cTrader Open API wire format, in the standard library.

Spotware's own SDKs pull in `protobuf` and `twisted`. This lane needs eleven
request types and a dozen response types, so a small, testable codec is cheaper
than a generated-message dependency tree -- and the field numbers below are
transcribed from Spotware's published `.proto` files, not guessed.

What is here, and where it came from:

* ``ProtoMessage`` (``payloadType`` 1, ``payload`` 2, ``clientMsgId`` 3) and the
  four-byte big-endian length prefix:
  https://help.ctrader.com/open-api/sending-receiving-protobuf/
* Field numbers and enum values for every message and model below:
  https://help.ctrader.com/open-api/messages/ and
  https://help.ctrader.com/open-api/model-messages/
* Prices on the wire are doubles, or unsigned integers in 1/100000 of a price
  unit (see ``PRICE_SCALE``); volume is in 1/100 of a unit.

Nothing here opens a socket or holds a credential.
"""

from __future__ import annotations

import struct

#: A framed message larger than this is refused rather than buffered.
MAX_MESSAGE = 4 * 1024 * 1024

#: Prices carried as integers are stated in 1/100000 of a price unit.
PRICE_SCALE = 100_000

#: Volume (and lot sizes) are carried in 1/100 of a unit.
VOLUME_SCALE = 100

_WIRE_VARINT, _WIRE_64, _WIRE_LEN, _WIRE_32 = 0, 1, 2, 5

#: payloadType -> (name, {field name: (field number, type)})
#: A type is "uint", "int", "bool", "double", "string", "bytes",
#: "msg:<Model>" or "rep:<type>".
MESSAGES: dict[int, tuple[str, dict[str, tuple[int, str]]]] = {
    2100: ("ProtoOAApplicationAuthReq", {
        "payloadType": (1, "uint"), "clientId": (2, "string"),
        "clientSecret": (3, "string")}),
    2101: ("ProtoOAApplicationAuthRes", {"payloadType": (1, "uint")}),
    2102: ("ProtoOAAccountAuthReq", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "accessToken": (3, "string")}),
    2103: ("ProtoOAAccountAuthRes", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int")}),
    2106: ("ProtoOANewOrderReq", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "symbolId": (3, "int"), "orderType": (4, "int"), "tradeSide": (5, "int"),
        "volume": (6, "int"), "limitPrice": (7, "double"), "stopPrice": (8, "double"),
        "timeInForce": (9, "int"), "expirationTimestamp": (10, "int"),
        "stopLoss": (11, "double"), "takeProfit": (12, "double"),
        "comment": (13, "string"), "relativeStopLoss": (19, "int"),
        "relativeTakeProfit": (20, "int"), "guaranteedStopLoss": (21, "bool"),
        "trailingStopLoss": (22, "bool"), "stopTriggerMethod": (23, "int")}),
    2110: ("ProtoOAAmendPositionSLTPReq", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "positionId": (3, "int"), "stopLoss": (4, "double"),
        "takeProfit": (5, "double"), "guaranteedStopLoss": (7, "bool"),
        "trailingStopLoss": (8, "bool"), "stopLossTriggerMethod": (9, "int")}),
    2111: ("ProtoOAClosePositionReq", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "positionId": (3, "int"), "volume": (4, "int")}),
    2114: ("ProtoOASymbolsListReq", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "includeArchivedSymbols": (3, "bool")}),
    2115: ("ProtoOASymbolsListRes", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "symbol": (3, "rep:msg:ProtoOALightSymbol")}),
    2116: ("ProtoOASymbolByIdReq", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "symbolId": (3, "rep:int")}),
    2117: ("ProtoOASymbolByIdRes", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "symbol": (3, "rep:msg:ProtoOASymbol")}),
    2121: ("ProtoOATraderReq", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int")}),
    2122: ("ProtoOATraderRes", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "trader": (3, "msg:ProtoOATrader")}),
    2124: ("ProtoOAReconcileReq", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int")}),
    2125: ("ProtoOAReconcileRes", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "position": (3, "rep:msg:ProtoOAPosition"),
        "order": (4, "rep:msg:ProtoOAOrder")}),
    2126: ("ProtoOAExecutionEvent", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "executionType": (3, "int"), "position": (4, "msg:ProtoOAPosition"),
        "order": (5, "msg:ProtoOAOrder"), "deal": (6, "msg:ProtoOADeal"),
        "errorCode": (9, "string"), "isServerEvent": (10, "bool")}),
    2127: ("ProtoOASubscribeSpotsReq", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "symbolId": (3, "rep:int"), "subscribeToSpotTimestamp": (4, "bool")}),
    2128: ("ProtoOASubscribeSpotsRes", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int")}),
    2131: ("ProtoOASpotEvent", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "symbolId": (3, "int"), "bid": (4, "uint"), "ask": (5, "uint"),
        "trendbar": (6, "rep:msg:ProtoOATrendbar"),
        "sessionClose": (7, "uint"), "timestamp": (8, "int")}),
    2132: ("ProtoOAOrderErrorEvent", {
        "payloadType": (1, "uint"), "errorCode": (2, "string"),
        "orderId": (3, "int"), "ctidTraderAccountId": (5, "int"),
        "positionId": (6, "int"), "description": (7, "string")}),
    2137: ("ProtoOAGetTrendbarsReq", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "fromTimestamp": (3, "int"), "toTimestamp": (4, "int"),
        "period": (5, "int"), "symbolId": (6, "int"), "count": (7, "uint")}),
    2138: ("ProtoOAGetTrendbarsRes", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "period": (3, "int"), "timestamp": (4, "int"),
        "trendbar": (5, "rep:msg:ProtoOATrendbar"), "symbolId": (6, "int"),
        "hasMore": (7, "bool")}),
    2142: ("ProtoOAErrorRes", {
        "payloadType": (1, "uint"), "ctidTraderAccountId": (2, "int"),
        "errorCode": (3, "string"), "description": (4, "string"),
        "maintenanceEndTimestamp": (5, "int"), "retryAfter": (6, "uint")}),
    2149: ("ProtoOAGetAccountListByAccessTokenReq", {
        "payloadType": (1, "uint"), "accessToken": (2, "string")}),
    2150: ("ProtoOAGetAccountListByAccessTokenRes", {
        "payloadType": (1, "uint"), "accessToken": (2, "string"),
        "ctidTraderAccount": (4, "rep:msg:ProtoOACtidTraderAccount")}),
    2173: ("ProtoOARefreshTokenReq", {
        "payloadType": (1, "uint"), "refreshToken": (2, "string")}),
    2174: ("ProtoOARefreshTokenRes", {
        "payloadType": (1, "uint"), "accessToken": (2, "string"),
        "tokenType": (3, "string"), "expiresIn": (4, "int"),
        "refreshToken": (5, "string")}),
}

MODELS: dict[str, dict[str, tuple[int, str]]] = {
    "ProtoOACtidTraderAccount": {
        "ctidTraderAccountId": (1, "uint"), "isLive": (2, "bool"),
        "traderLogin": (3, "int"), "brokerTitleShort": (6, "string")},
    "ProtoOALightSymbol": {
        "symbolId": (1, "int"), "symbolName": (2, "string"), "enabled": (3, "bool"),
        "symbolCategoryId": (6, "int"), "description": (7, "string")},
    "ProtoOASymbol": {
        "symbolId": (1, "int"), "digits": (2, "int"), "pipPosition": (3, "int"),
        "enableShortSelling": (4, "bool"), "maxVolume": (9, "int"),
        "minVolume": (10, "int"), "stepVolume": (11, "int"),
        "commissionType": (15, "int"), "slDistance": (16, "uint"),
        "tpDistance": (17, "uint"), "distanceSetIn": (20, "int"),
        "lotSize": (30, "int"), "measurementUnits": (40, "string")},
    "ProtoOATrader": {
        "ctidTraderAccountId": (1, "int"), "balance": (2, "int"),
        "accessRights": (7, "int"), "depositAssetId": (8, "int"),
        "swapFree": (9, "bool"), "leverageInCents": (10, "uint"),
        "traderLogin": (14, "int"), "accountType": (15, "int"),
        "moneyDigits": (20, "uint")},
    "ProtoOATradeData": {
        "symbolId": (1, "int"), "volume": (2, "int"), "tradeSide": (3, "int"),
        "openTimestamp": (4, "int"), "label": (5, "string"),
        "closeTimestamp": (9, "uint")},
    "ProtoOAPosition": {
        "positionId": (1, "int"), "tradeData": (2, "msg:ProtoOATradeData"),
        "positionStatus": (3, "int"), "swap": (4, "int"), "price": (5, "double"),
        "stopLoss": (6, "double"), "takeProfit": (7, "double"),
        "utcLastUpdateTimestamp": (8, "int"), "usedMargin": (13, "uint")},
    "ProtoOAOrder": {
        "orderId": (1, "int"), "tradeData": (2, "msg:ProtoOATradeData"),
        "orderType": (3, "int"), "orderStatus": (4, "int"),
        "executionPrice": (7, "double"), "executedVolume": (8, "int"),
        "timeInForce": (18, "int"), "positionId": (19, "int")},
    "ProtoOADeal": {
        "dealId": (1, "int"), "orderId": (2, "int"), "positionId": (3, "int"),
        "volume": (4, "int"), "filledVolume": (5, "int"), "symbolId": (6, "int"),
        "executionTimestamp": (8, "int"), "executionPrice": (10, "double"),
        "tradeSide": (11, "int"), "dealStatus": (12, "int"),
        "closePositionDetail": (16, "msg:ProtoOAClosePositionDetail")},
    "ProtoOAClosePositionDetail": {
        "entryPrice": (1, "double"), "grossProfit": (2, "int"), "swap": (3, "int"),
        "commission": (4, "int"), "balance": (5, "int"), "moneyDigits": (9, "uint")},
    "ProtoOATrendbar": {
        "volume": (3, "int"), "period": (4, "int"), "low": (5, "int"),
        "deltaOpen": (6, "uint"), "deltaClose": (7, "uint"), "deltaHigh": (8, "uint"),
        "utcTimestampInMinutes": (9, "uint")},
}

#: Enum values used by this lane, straight from the published proto.
ORDER_TYPE_MARKET = 1
TRADE_SIDE_BUY, TRADE_SIDE_SELL = 1, 2
TIME_IN_FORCE_IOC = 3
EXECUTION_ORDER_ACCEPTED = 2
EXECUTION_ORDER_FILLED = 3
EXECUTION_ORDER_REJECTED = 7
EXECUTION_ORDER_PARTIAL_FILL = 11
TRENDBAR_M1, TRENDBAR_M15, TRENDBAR_M30, TRENDBAR_H1 = 1, 7, 8, 9


# --------------------------------------------------------------------------- #
# primitives
# --------------------------------------------------------------------------- #

def _varint(value: int) -> bytes:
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


def _read_varint(buf: bytes, i: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        if i >= len(buf):
            raise ValueError("truncated varint")
        byte = buf[i]
        i += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, i
        shift += 7
        if shift > 63:
            raise ValueError("varint too long")


def _key(number: int, wire: int) -> bytes:
    return _varint((number << 3) | wire)


def _wire_type(ftype: str) -> int:
    if ftype.startswith("rep:"):
        return _wire_type(ftype[4:])
    if ftype.startswith("msg:"):
        return _WIRE_LEN
    return {"uint": _WIRE_VARINT, "int": _WIRE_VARINT, "bool": _WIRE_VARINT,
            "double": _WIRE_64, "string": _WIRE_LEN, "bytes": _WIRE_LEN}[ftype]


def _encode_value(number: int, ftype: str, value) -> bytes:
    wire = _wire_type(ftype)
    if ftype == "double":
        return _key(number, _WIRE_64) + struct.pack("<d", float(value))
    if ftype in ("uint", "int"):
        return _key(number, _WIRE_VARINT) + _varint(int(value))
    if ftype == "bool":
        return _key(number, _WIRE_VARINT) + _varint(1 if value else 0)
    if ftype == "string":
        raw = str(value).encode("utf-8")
        return _key(number, _WIRE_LEN) + _varint(len(raw)) + raw
    if ftype == "bytes":
        raw = bytes(value)
        return _key(number, _WIRE_LEN) + _varint(len(raw)) + raw
    if ftype.startswith("msg:"):
        raw = _encode(MODELS[ftype[4:]], value)
        return _key(number, _WIRE_LEN) + _varint(len(raw)) + raw
    raise ValueError(f"unknown field type {ftype}")


def _encode(fields: dict[str, tuple[int, str]], values: dict, payload_type: int | None = None) -> bytes:
    out = bytearray()
    for name, (number, ftype) in fields.items():
        if name == "payloadType" and payload_type is not None:
            out += _key(number, _WIRE_VARINT) + _varint(payload_type)
            continue
        if name not in values or values[name] is None:
            continue
        value = values[name]
        if ftype.startswith("rep:"):
            inner = ftype[4:]
            for item in value:
                out += _encode_value(number, inner, item)
        else:
            out += _encode_value(number, ftype, value)
    return bytes(out)


def _skip(buf: bytes, i: int, wire: int) -> int:
    if wire == _WIRE_VARINT:
        _, i = _read_varint(buf, i)
        return i
    if wire == _WIRE_64:
        return i + 8
    if wire == _WIRE_32:
        return i + 4
    if wire == _WIRE_LEN:
        length, i = _read_varint(buf, i)
        return i + length
    raise ValueError(f"unsupported wire type {wire}")


def _decode(fields: dict[str, tuple[int, str]], buf: bytes) -> dict:
    by_number = {number: (name, ftype) for name, (number, ftype) in fields.items()}
    out: dict = {}
    i = 0
    while i < len(buf):
        key, i = _read_varint(buf, i)
        number, wire = key >> 3, key & 0x7
        known = by_number.get(number)
        if known is None:
            i = _skip(buf, i, wire)
            continue
        name, ftype = known
        repeated = ftype.startswith("rep:")
        base = ftype[4:] if repeated else ftype
        if base == "double":
            value = struct.unpack("<d", buf[i:i + 8])[0]
            i += 8
        elif base in ("uint", "int", "bool"):
            raw, i = _read_varint(buf, i)
            if base == "bool":
                value = bool(raw)
            elif base == "int" and raw >= 1 << 63:
                value = raw - (1 << 64)
            else:
                value = raw
        elif base == "bytes":
            length, i = _read_varint(buf, i)
            value = buf[i:i + length]
            i += length
        elif base == "string":
            length, i = _read_varint(buf, i)
            value = buf[i:i + length].decode("utf-8", "replace")
            i += length
        elif base.startswith("msg:"):
            length, i = _read_varint(buf, i)
            value = _decode(MODELS[base[4:]], buf[i:i + length])
            i += length
        else:
            raise ValueError(f"unknown field type {ftype}")
        if repeated:
            out.setdefault(name, []).append(value)
        else:
            out[name] = value
    return out


# --------------------------------------------------------------------------- #
# the envelope and the frame
# --------------------------------------------------------------------------- #

def encode(payload_type: int, values: dict) -> bytes:
    """Serialise a message body (without the length prefix)."""
    if payload_type not in MESSAGES:
        raise ValueError(f"unsupported payload type {payload_type}")
    return _encode(MESSAGES[payload_type][1], values, payload_type)


def decode(payload_type: int, payload: bytes) -> dict:
    """Deserialise a message body. Unknown fields are skipped, never guessed.

    ``payloadType`` is dropped: the caller already knows the type, and echoing it
    back into every decoded body invites a field named like a value.
    """
    if payload_type not in MESSAGES:
        return {}
    body = _decode(MESSAGES[payload_type][1], payload)
    body.pop("payloadType", None)
    return body


def frame(payload_type: int, payload: bytes = b"", client_msg_id: str = "") -> bytes:
    """4-byte big-endian length, then a ``ProtoMessage`` envelope.

    Both halves of Spotware's own SDKs write the length big-endian on the wire
    (the C# reader reverses it, the Python SDK packs ``!I``), so that is what
    this does.
    """
    body = bytearray()
    body += _key(1, _WIRE_VARINT) + _varint(payload_type)
    if payload:
        body += _key(2, _WIRE_LEN) + _varint(len(payload)) + payload
    if client_msg_id:
        raw = client_msg_id.encode("utf-8")
        body += _key(3, _WIRE_LEN) + _varint(len(raw)) + raw
    if len(body) > MAX_MESSAGE:
        raise ValueError("message too large")
    return struct.pack("!I", len(body)) + bytes(body)


def split(buf: bytes) -> tuple[list[tuple[int, bytes, str]], bytes]:
    """Pull every complete framed message out of ``buf``, return the remainder."""
    messages: list[tuple[int, bytes, str]] = []
    while len(buf) >= 4:
        (length,) = struct.unpack("!I", buf[:4])
        if length <= 0 or length > MAX_MESSAGE:
            raise ValueError(f"implausible frame length {length}")
        if len(buf) < 4 + length:
            break
        body = buf[4:4 + length]
        buf = buf[4 + length:]
        fields = {"payloadType": (1, "uint"), "payload": (2, "bytes"),
                  "clientMsgId": (3, "string")}
        envelope = _decode(fields, body)
        messages.append((int(envelope.get("payloadType", 0)),
                         envelope.get("payload", b""),
                         envelope.get("clientMsgId", "") or ""))
    return messages, buf
