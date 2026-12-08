"""The demo-only cTrader Open API transport.

What this does
--------------
Connects over TLS to Spotware's **demo** proxy, authorises the application with
the client id and secret, exchanges the stored refresh token for an access
token, authorises account 5385798, and then offers the seven calls the lane
needs: trader/balance, symbol lookup, M1 and H1 bars, spot quotes, a market
order with a stop and a target, an amend for protection the broker dropped, and
a close.

What it refuses
---------------
* Any host that is not ``demo.ctraderapi.com``. There is no parameter that
  changes this and no environment variable that overrides it: a live host is a
  different constant in Spotware's documentation, not a setting here.
* Any account id other than the demo account 5385798, on every order, amend and
  close -- checked again at the call site, not only at construction.
* Credentials from anywhere but the environment (``CTRADER_CLIENT_ID``,
  ``CTRADER_CLIENT_SECRET`` and either ``CTRADER_REFRESH_TOKEN`` or
  ``CTRADER_ACCESS_TOKEN``). They are held on the instance, never logged, and
  ``__repr__`` is written so a traceback cannot print them.

Framing and message types are in ``ctrader_proto``; sizing and order fields are
in ``ctrader_orders``.
"""

from __future__ import annotations

import os
import socket
import ssl
import time
import uuid
from datetime import datetime, timezone

import ctrader_orders as orders
import ctrader_proto as proto

DEMO_HOST = "demo.ctraderapi.com"
DEMO_PORT = 5035              # TLS; 5036 is the WebSocket port and is not used
DEMO_ACCOUNT_ID = 5385798

#: Reconnecting is the lane's job, not this object's: one connection, one session.
DEFAULT_TIMEOUT = 20.0

REQUIRED_ENV = ("CTRADER_CLIENT_ID", "CTRADER_CLIENT_SECRET")


class CtraderError(RuntimeError):
    """The transport cannot do what was asked, and says why."""


class DemoOnlyRefusal(CtraderError):
    """Something tried to point this object at a live host or another account."""


def assert_demo(host: str, account_id: int) -> None:
    """Raise unless this is the demo proxy and the demo account.

    Called by the constructor *and* by every order, amend and close. A single
    check at construction would be enough only if the attributes were immutable;
    they are not, so the boundary is checked where the money is.
    """
    if str(host).strip().lower() != DEMO_HOST:
        raise DemoOnlyRefusal(
            f"refusing host {host!r}: this transport only speaks to {DEMO_HOST} (demo). "
            "Live trading is not a configuration option.")
    if int(account_id) != DEMO_ACCOUNT_ID:
        raise DemoOnlyRefusal(
            f"refusing account {account_id!r}: demo {DEMO_ACCOUNT_ID} is the only account "
            "this lane may touch.")


class Transport:
    """One TLS connection to the demo Open API, with request/response pairing."""

    def __init__(self, client_id: str, client_secret: str, *,
                 refresh_token: str | None = None, access_token: str | None = None,
                 account_id: int = DEMO_ACCOUNT_ID, host: str = DEMO_HOST,
                 port: int = DEMO_PORT, timeout: float = DEFAULT_TIMEOUT, log=None):
        assert_demo(host, account_id)
        if not client_id or not client_secret:
            raise CtraderError("client id and secret are required")
        if not refresh_token and not access_token:
            raise CtraderError("a refresh token or an access token is required")
        self.account_id = int(account_id)
        self.host = host
        self.port = int(port)
        self.timeout = float(timeout)
        self.log = log
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token or ""
        self._access_token = access_token or ""
        self._sock: ssl.SSLSocket | None = None
        self._buf = b""
        self.events: list[tuple[int, dict]] = []     # spot events drained off the wire
        self.trader: dict = {}

    # -- lifecycle ---------------------------------------------------------- #

    def __repr__(self) -> str:
        return f"Transport(demo={self.host}:{self.port}, account={self.account_id})"

    __str__ = __repr__

    def connect(self) -> "Transport":
        assert_demo(self.host, self.account_id)
        context = ssl.create_default_context()
        raw = socket.create_connection((self.host, self.port), timeout=self.timeout)
        self._sock = context.wrap_socket(raw, server_hostname=self.host)
        self._sock.settimeout(self.timeout)
        self._buf = b""
        return self

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None

    def __enter__(self):
        return self.connect()

    def __exit__(self, *exc_info):
        self.close()

    # -- wire --------------------------------------------------------------- #

    def _write(self, payload_type: int, fields: dict, client_msg_id: str) -> str:
        if self._sock is None:
            raise CtraderError("not connected")
        body = proto.encode(payload_type, fields)
        self._sock.sendall(proto.frame(payload_type, body, client_msg_id))
        return client_msg_id

    def _read_frame(self, timeout: float | None = None) -> tuple[int, dict, str]:
        """Read one framed message, or raise on timeout/closure."""
        if self._sock is None:
            raise CtraderError("not connected")
        self._sock.settimeout(self.timeout if timeout is None else timeout)
        while True:
            messages, self._buf = proto.split(self._buf)
            if messages:
                payload_type, payload, msg_id = messages[0]
                body = proto.decode(payload_type, payload)
                return payload_type, body, msg_id
            chunk = self._sock.recv(65536)
            if not chunk:
                raise CtraderError("the demo proxy closed the connection")
            self._buf += chunk

    def request(self, payload_type: int, fields: dict, expect: int,
                timeout: float | None = None) -> dict:
        """Send one request and wait for the response carrying its client msg id."""
        msg_id = self._write(payload_type, fields, str(uuid.uuid4()))
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        while time.monotonic() < deadline:
            got_type, body, got_id = self._read_frame(timeout=max(0.1, deadline - time.monotonic()))
            if got_type == 2142:                      # ProtoOAErrorRes
                raise CtraderError(_error_text(body))
            if got_type == 2132:                      # ProtoOAOrderErrorEvent
                raise CtraderError(_error_text(body, kind="order"))
            if got_type == 2131:                      # spot event: keep, keep reading
                self.events.append((got_type, body))
                continue
            if got_id and got_id != msg_id:
                self.events.append((got_type, body))
                continue
            if got_type != expect:
                raise CtraderError(f"expected payload {expect}, got {got_type}")
            return body
        raise CtraderError(f"no response to payload {payload_type} within {self.timeout:.0f}s")

    def drain(self, limit: int = 200) -> list[dict]:
        """Take whatever spot events are already on the wire, without blocking."""
        for _ in range(limit):
            if self._sock is None:
                return [b for t, b in self.events if t == 2131]
            try:
                payload_type, body, _msg_id = self._read_frame(timeout=0.05)
            except (socket.timeout, TimeoutError, ssl.SSLError):
                break
            except CtraderError:
                break
            if payload_type == 2131:
                self.events.append((payload_type, body))
        return [b for t, b in self.events if t == 2131]

    # -- authentication ----------------------------------------------------- #

    def application_auth(self) -> None:
        self.request(2100, {"clientId": self._client_id,
                            "clientSecret": self._client_secret}, expect=2101)

    def acquire_access_token(self) -> str:
        """Exchange the stored refresh token for an access token, in memory only.

        The response also carries a new refresh token; it is used for this
        process and never written anywhere, because a token in a file is a token
        in the repository.
        """
        if self._access_token:
            return self._access_token
        res = self.request(2173, {"refreshToken": self._refresh_token}, expect=2174)
        self._access_token = str(res.get("accessToken") or "")
        if not self._access_token:
            raise CtraderError("the refresh exchange returned no access token")
        return self._access_token

    def accounts(self) -> list[dict]:
        res = self.request(2149, {"accessToken": self.acquire_access_token()}, expect=2150)
        return list(res.get("ctidTraderAccount") or [])

    def account_auth(self) -> None:
        self.request(2102, {"ctidTraderAccountId": self.account_id,
                            "accessToken": self.acquire_access_token()}, expect=2103)

    def login(self) -> "Transport":
        """connect -> app auth -> token -> account auth, in Spotware's order."""
        self.connect()
        self.application_auth()
        listed = {int(a.get("ctidTraderAccountId") or 0): a for a in self.accounts()}
        if self.account_id not in listed:
            raise CtraderError(f"demo account {self.account_id} is not on this login's account list")
        if listed[self.account_id].get("isLive"):
            raise DemoOnlyRefusal(f"account {self.account_id} reports isLive -- refusing")
        self.account_auth()
        return self

    # -- account and symbols ------------------------------------------------- #

    def trader_info(self) -> dict:
        res = self.request(2121, {"ctidTraderAccountId": self.account_id}, expect=2122)
        trader = dict(res.get("trader") or {})
        self.trader = trader
        return trader

    def balance(self) -> float:
        """Account balance in the deposit currency, using the account's own scale."""
        trader = self.trader_info()
        digits = int(trader.get("moneyDigits") or 0)
        return float(trader.get("balance") or 0) / (10 ** digits)

    def symbols(self) -> list[dict]:
        res = self.request(2114, {"ctidTraderAccountId": self.account_id}, expect=2115)
        return list(res.get("symbol") or [])

    def symbol_info(self, symbol_ids: list[int]) -> list[dict]:
        res = self.request(2116, {"ctidTraderAccountId": self.account_id,
                                  "symbolId": [int(i) for i in symbol_ids]}, expect=2117)
        return list(res.get("symbol") or [])

    def find_symbol(self, names: list[str]) -> dict:
        """Locate the broker's own symbol, by name, from its own list.

        The names are candidates, not assumptions: the id, digits, minimum
        volume and step all come back from the broker, and a miss is a refusal so
        the lane can say which names it looked for.
        """
        wanted = [str(n).strip() for n in names if str(n).strip()]
        lowered = {name.lower(): name for name in wanted}
        found = None
        for light in self.symbols():
            name = str(light.get("symbolName") or "")
            if name.lower() in lowered and light.get("enabled", True):
                found = int(light.get("symbolId") or 0)
                break
        if not found:
            near = sorted({str(s.get("symbolName")) for s in self.symbols()
                           if any(t in str(s.get("symbolName") or "").upper()
                                  for t in ("US100", "NAS", "USTEC", "NDX"))})
            raise CtraderError(f"symbol {wanted} not found on demo {self.account_id}; "
                               f"closest names on the account: {near[:10]}")
        full = self.symbol_info([found])
        if not full:
            raise CtraderError(f"symbol {wanted[0]} has no full definition")
        info = dict(full[0])
        info.setdefault("symbolName", wanted[0])
        return info

    # -- market data --------------------------------------------------------- #

    def trendbars(self, symbol_id: int, period: int, count: int = 300,
                  to_ts_ms: int | None = None) -> list[dict]:
        """Closed bars, oldest first, with the relative prices resolved."""
        to_ms = int(to_ts_ms or time.time() * 1000)
        minutes = {proto.TRENDBAR_M1: 1, proto.TRENDBAR_M15: 15,
                   proto.TRENDBAR_M30: 30, proto.TRENDBAR_H1: 60}[period]
        from_ms = to_ms - count * minutes * 60_000
        res = self.request(2137, {
            "ctidTraderAccountId": self.account_id, "symbolId": int(symbol_id),
            "period": period, "count": int(count),
            "fromTimestamp": int(from_ms), "toTimestamp": int(to_ms)}, expect=2138)
        out = []
        for bar in res.get("trendbar") or []:
            low = int(bar.get("low") or 0) / proto.PRICE_SCALE
            out.append({
                "at": datetime.fromtimestamp(int(bar.get("utcTimestampInMinutes") or 0) * 60,
                                             tz=timezone.utc),
                "open": (int(bar.get("low") or 0) + int(bar.get("deltaOpen") or 0)) / proto.PRICE_SCALE,
                "high": (int(bar.get("low") or 0) + int(bar.get("deltaHigh") or 0)) / proto.PRICE_SCALE,
                "low": low,
                "close": (int(bar.get("low") or 0) + int(bar.get("deltaClose") or 0)) / proto.PRICE_SCALE,
                "volume": float(bar.get("volume") or 0)})
        return out

    def subscribe_spots(self, symbol_id: int) -> None:
        self.request(2127, {"ctidTraderAccountId": self.account_id,
                            "symbolId": [int(symbol_id)],
                            "subscribeToSpotTimestamp": True}, expect=2128)

    @staticmethod
    def quote_from_event(event: dict) -> dict | None:
        bid = event.get("bid")
        ask = event.get("ask")
        if not bid or not ask:
            return None
        return {"bid": int(bid) / proto.PRICE_SCALE,
                "ask": int(ask) / proto.PRICE_SCALE,
                "at": int(event.get("timestamp") or 0)}

    # -- trading (demo only) -------------------------------------------------- #

    def new_market_order(self, payload: dict) -> dict:
        """Send the order and return the position the broker reports.

        A rejection can arrive as an execution event carrying an error code
        rather than as a separate error message, so it is checked here: an order
        that was refused must never be recorded as an open position.
        """
        assert_demo(self.host, self.account_id)
        if int(payload.get("ctidTraderAccountId") or 0) != DEMO_ACCOUNT_ID:
            raise DemoOnlyRefusal("order payload is not addressed to the demo account")
        event = self.request(2106, payload, expect=2126)
        if event.get("errorCode"):
            raise CtraderError(f"the demo rejected the order: {event['errorCode']}")
        return self._position_from(event, payload)

    def amend_protection(self, position_id: int, stop: float, target: float) -> dict:
        assert_demo(self.host, self.account_id)
        event = self.request(2110, {
            "ctidTraderAccountId": self.account_id, "positionId": int(position_id),
            "stopLoss": float(stop), "takeProfit": float(target)}, expect=2126)
        return self._position_from(event, {})

    def close_position(self, position_id: int, volume: int) -> dict:
        assert_demo(self.host, self.account_id)
        event = self.request(2111, {
            "ctidTraderAccountId": self.account_id, "positionId": int(position_id),
            "volume": int(volume)}, expect=2126)
        return {"executionType": event.get("executionType"),
                "deal": event.get("deal") or {},
                "position": event.get("position") or {}}

    def positions(self) -> list[dict]:
        res = self.request(2124, {"ctidTraderAccountId": self.account_id}, expect=2125)
        return list(res.get("position") or [])

    @staticmethod
    def _position_from(event: dict, payload: dict) -> dict:
        position = dict(event.get("position") or {})
        trade = dict(position.get("tradeData") or {})
        return {
            "position_id": int(position.get("positionId") or 0),
            "price": float(position.get("price") or 0.0),
            "stop_loss": float(position.get("stopLoss") or 0.0),
            "take_profit": float(position.get("takeProfit") or 0.0),
            "volume": int(trade.get("volume") or payload.get("volume") or 0),
            "execution_type": event.get("executionType"),
            "raw": event,
        }

    def place_protected(self, *, side: str, volume: int, entry: float, stop: float,
                        target: float, symbol: dict, comment: str = "") -> dict:
        """Market entry that cannot be left without a stop.

        Spotware documents absolute stop/target as unsupported on MARKET orders,
        so the order carries the relative distances. The broker's reply is then
        checked: if the position came back without both prices, they are amended
        on; if the amend does not land them, the position is closed at once. An
        unguarded position on a demo account is still a broken trade.
        """
        payload = orders.build_market_order(
            side=side, volume=volume, entry=entry, stop=stop, target=target,
            account_id=self.account_id, symbol_id=int(symbol["symbolId"]),
            digits=int(symbol.get("digits") or 2), comment=comment)
        placed = self.new_market_order(payload)
        if placed["position_id"] and not orders.is_protected(placed):
            placed = self.amend_protection(placed["position_id"], stop, target)
            placed["amended"] = True
            if not orders.is_protected(placed):
                self.close_position(placed["position_id"], placed["volume"] or volume)
                raise CtraderError(
                    "the demo broker accepted the order but not its stop or target; "
                    "the position was closed rather than left unprotected")
        return placed


def _error_text(body: dict, kind: str = "api") -> str:
    code = body.get("errorCode") or "UNKNOWN"
    detail = body.get("description") or ""
    return f"cTrader {kind} error {code}" + (f": {detail}" if detail else "")


def from_env(account_id: int = DEMO_ACCOUNT_ID, *, log=None, env: dict | None = None) -> Transport:
    """Build a transport from the environment, naming what is missing.

    Only variable *names* are reported, never values: a missing secret is an
    instruction to add it in GitHub, not an excuse to print the one that is there.
    """
    source = os.environ if env is None else env
    missing = [name for name in REQUIRED_ENV if not source.get(name)]
    if not source.get("CTRADER_REFRESH_TOKEN") and not source.get("CTRADER_ACCESS_TOKEN"):
        missing.append("CTRADER_REFRESH_TOKEN")
    if missing:
        raise CtraderError("missing environment secret(s): " + ", ".join(missing))
    return Transport(source["CTRADER_CLIENT_ID"], source["CTRADER_CLIENT_SECRET"],
                     refresh_token=source.get("CTRADER_REFRESH_TOKEN"),
                     access_token=source.get("CTRADER_ACCESS_TOKEN"),
                     account_id=account_id, log=log)
