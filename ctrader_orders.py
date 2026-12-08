"""Order sizing and order construction for the cTrader lane, with no connection.

Every function here is pure: prices and a symbol's own metadata in, a request
dictionary out. That is deliberate -- the arithmetic that decides how much money
is at risk is the part that must be pinned by tests, not the socket.

The units are Spotware's, and they are easy to get wrong:

* ``volume`` is in **1/100 of a unit** (``ProtoOANewOrderReq.volume``: "1000 in
  protocol means 10.00 units"), so 1.00 unit is 100.
* ``relativeStopLoss`` / ``relativeTakeProfit`` are the **distance** from the
  entry in 1/100000 of a price unit, and their direction is implied by the side:
  for a BUY, stop = entry - relativeStopLoss; for a SELL, stop = entry +
  relativeStopLoss. Absolute ``stopLoss``/``takeProfit`` are documented as not
  supported on MARKET orders, which is why the order carries the relative form
  and the position is amended afterwards if the broker did not keep it.
* Volume comes from the symbol's own ``minVolume``/``stepVolume``/``lotSize`` at
  runtime. Nothing about US100's contract is hardcoded: if the broker's numbers
  differ from Pepperstone's published ones, the broker's numbers win.

https://help.ctrader.com/open-api/messages/  (ProtoOANewOrderReq)
https://help.ctrader.com/open-api/model-messages/  (ProtoOASymbol)
"""

from __future__ import annotations

import ctrader_proto as proto

VOLUME_SCALE = 100
PRICE_SCALE = 100_000


class OrderRefused(ValueError):
    """The order cannot be built honestly, so it is not built."""


def round_price(price: float, digits: int) -> float:
    return round(float(price), int(digits))


def size_volume(risk_usd: float, entry: float, stop: float, symbol: dict) -> dict:
    """Volume in 1/100 units for a fixed-fractional risk and a stop distance.

    A unit of a USD-quoted index CFD earns one account-currency unit per price
    point, so units = risk / distance and volume = units * 100. The result is
    floored to the symbol's own ``stepVolume``; it is never rounded up, because
    rounding up would quietly risk more than the caller asked for.

    Returns ``{"ok": True, "volume": int, "units": float}`` or
    ``{"ok": False, "why": ...}``. A volume under ``minVolume`` is a refusal, not
    a bump: taking a bigger position than the risk allows is how a stop stops
    being a stop.
    """
    distance = abs(float(entry) - float(stop))
    if distance <= 0:
        return {"ok": False, "why": "stop distance is zero"}
    if float(risk_usd) <= 0:
        return {"ok": False, "why": "risk budget is not positive"}

    units = float(risk_usd) / distance
    step = int(symbol.get("stepVolume") or 1)
    minimum = int(symbol.get("minVolume") or 1)
    maximum = int(symbol.get("maxVolume") or 0)
    if step <= 0:
        return {"ok": False, "why": f"symbol stepVolume {step} is not usable"}
    volume = int(units * VOLUME_SCALE // step * step)
    if volume < minimum:
        return {"ok": False,
                "why": (f"{volume / VOLUME_SCALE:.2f} units is under the symbol minimum "
                        f"{minimum / VOLUME_SCALE:.2f} -- refusing rather than risking more")}
    if maximum and volume > maximum:
        volume = int(maximum // step * step)
    return {"ok": True, "volume": volume, "units": volume / VOLUME_SCALE}


def build_market_order(*, side: str, volume: int, entry: float, stop: float,
                       target: float, account_id: int, symbol_id: int,
                       digits: int = 2, comment: str = "") -> dict:
    """The fields of a ``ProtoOANewOrderReq`` for a market entry with protection.

    The stop and the target are validated against the entry before anything is
    serialised: a long with its stop above the entry, or a target below it, is a
    refusal rather than an order the broker will reject later.
    """
    entry, stop, target = float(entry), float(stop), float(target)
    if side == "long":
        if not stop < entry < target:
            raise OrderRefused(f"long protection is inverted: stop {stop} entry {entry} target {target}")
        trade_side = proto.TRADE_SIDE_BUY
    elif side == "short":
        if not target < entry < stop:
            raise OrderRefused(f"short protection is inverted: stop {stop} entry {entry} target {target}")
        trade_side = proto.TRADE_SIDE_SELL
    else:
        raise OrderRefused(f"unknown side {side!r}")
    if int(volume) <= 0:
        raise OrderRefused(f"volume {volume} is not positive")

    return {
        "ctidTraderAccountId": int(account_id),
        "symbolId": int(symbol_id),
        "orderType": proto.ORDER_TYPE_MARKET,
        "tradeSide": trade_side,
        "volume": int(volume),
        "timeInForce": proto.TIME_IN_FORCE_IOC,
        "relativeStopLoss": int(round(abs(entry - stop) * PRICE_SCALE)),
        "relativeTakeProfit": int(round(abs(target - entry) * PRICE_SCALE)),
        "comment": comment[:50],
    }


def is_protected(position: dict) -> bool:
    """True when a normalised position (see ctrader_transport) carries both prices."""
    return bool(position.get("stop_loss")) and bool(position.get("take_profit"))
