"""Strategy-agnostic execution and risk engine.

Every entry decision the bot makes passes through this module. A strategy says
what it wants; the engine decides whether the account is allowed to do it. The
rules here exist because the owner does not trust his own psychology, so they are
enforced in code and persisted in the state file -- not written in a checklist.

What it refuses, in order of the check:

1. More than one entry per market per UTC session, ever. A stopped-out market is
   done for the day, in either direction.
2. Revenge: a market that lost today is closed for the day; two consecutive
   losing trades anywhere in the book close the whole book for the day.
3. Adding to an open position (no doubling down, no averaging into a loser).
4. Any size that breaks fixed-fractional risk, the per-trade notional cap, or the
   total exposure cap.
5. The daily loss limit, the weekly loss limit, and the 12% drawdown kill switch
   (the kill switch itself stays in guard.py and still blocks entries).
6. New entries during a cool-down, with the reason recorded.
7. A trade whose expected edge is smaller than its round-trip cost, and a trade
   whose costs are out of proportion to the risk it is taking.

Costs are part of the engine: spread plus a stated fee and slippage per side.
Realised P&L recorded by the bot is net of them.

This module holds no strategy logic and never places an order.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

LEDGER_VERSION = 1

#: Rule modules that can be plugged in. Both ship disabled; neither has been
#: measured, so enabling one is a research decision, not an edge claim.
RULE_NAMES = ("orb", "crt")

ENGINE_DEFAULTS = {
    "enabled": True,
    "allow_short": False,
    "max_notional_usd": 25_000.0,
    "max_exposure_pct": 50.0,
    "max_open_positions": 2,
    "risk_per_trade_pct": 1.0,
    "max_position_pct": 25.0,
    "daily_loss_limit_pct": 3.0,
    "weekly_loss_limit_pct": 5.0,
    "cooldown_daily_loss_pct": 2.5,
    "cooldown_streak": 2,
    "cooldown_days": 2,
    "max_cost_pct_of_risk": 25.0,
    "assumed_edge_bps": 90.0,
    #: Off everywhere except a lane the owner explicitly asked to measure. It
    #: skips ONLY the "edge is below cost" refusal; every other guard applies.
    "measurement_mode": False,
    "strategies": {name: False for name in RULE_NAMES},
    "costs": {"fee_bps": 25.0, "slip_bps": 5.0, "spread_bps": 4.0},
}


def _utc_day(value: date | str | None = None) -> str:
    if value is None:
        return datetime.now(timezone.utc).date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


@dataclass(frozen=True)
class Costs:
    """Fee, slippage and spread, all in basis points.

    Spread is quoted for the round trip, so each side carries half of it. A
    round trip therefore costs 2 * (fee + slip + spread/2) -- charged once per
    side, never twice on the same leg.
    """

    fee_bps: float = 25.0
    slip_bps: float = 5.0
    spread_bps: float = 4.0

    @property
    def per_side_bps(self) -> float:
        return float(self.fee_bps) + float(self.slip_bps) + float(self.spread_bps) / 2.0

    @property
    def round_trip_bps(self) -> float:
        return 2.0 * self.per_side_bps

    def round_trip_cost(self, notional: float) -> float:
        return abs(float(notional)) * self.round_trip_bps / 10_000.0


class Engine:
    """The account's risk gate. One instance per bot cycle, persisted in state."""

    def __init__(self, cfg: dict, state: dict, *, equity: float, log=None,
                 day: date | str | None = None):
        self.cfg = cfg
        self.state = state
        self.log = log
        self.day = _utc_day(day)
        self.equity = float(equity)

        raw = cfg.get("engine") or {}
        conf = {k: v for k, v in raw.items() if k not in ("costs", "strategies")}
        self.conf = {**ENGINE_DEFAULTS, **conf}
        self.conf["strategies"] = {**ENGINE_DEFAULTS["strategies"],
                                   **(raw.get("strategies") or {})}
        self.conf["costs"] = {**ENGINE_DEFAULTS["costs"], **(raw.get("costs") or {})}
        self.costs = Costs(**self.conf["costs"])

        ledger = state.get("engine")
        if not isinstance(ledger, dict):
            ledger = state["engine"] = {}
        ledger.setdefault("version", LEDGER_VERSION)
        ledger.setdefault("sessions", {})
        ledger.setdefault("consecutive_losses", 0)
        ledger.setdefault("cooldown_until", None)
        ledger.setdefault("cooldown_reason", None)
        ledger.setdefault("refusals", [])
        ledger.setdefault("entries_total", 0)
        base_risk = float(cfg.get("risk_per_trade_pct") or self.conf["risk_per_trade_pct"])
        ledger.setdefault("risk_cap_pct", base_risk)
        self.ledger = ledger
        self._roll()

    # -- state housekeeping -------------------------------------------------- #

    def _roll(self) -> None:
        """Start a new session, prune old ones, and anchor the week on change."""
        sessions = self.ledger["sessions"]
        if not isinstance(sessions, dict):
            sessions = self.ledger["sessions"] = {}
        sessions.setdefault(self.day, {})
        for old in sorted(sessions)[:-3]:
            sessions.pop(old, None)

        week = date.fromisoformat(self.day).isocalendar()[:2]
        if list(week) != self.ledger.get("week"):
            self.ledger["week"] = list(week)
            self.ledger["week_start_equity"] = round(float(self.equity), 2)

    # -- sizing -------------------------------------------------------------- #

    @property
    def requested_risk_pct(self) -> float:
        return float(self.cfg.get("risk_per_trade_pct") or self.conf["risk_per_trade_pct"])

    @property
    def effective_risk_pct(self) -> float:
        """Risk actually allowed now. It can only fall after a loss, never rise."""
        cap = float(self.ledger.get("risk_cap_pct") or self.requested_risk_pct)
        return min(self.requested_risk_pct, cap)

    def size_position(self, equity: float, entry_price: float,
                      stop_distance: float) -> tuple[float, float]:
        """Fixed-fractional size, capped. Returns (notional, risk_usd)."""
        equity, entry_price, stop_distance = float(equity), float(entry_price), float(stop_distance)
        if equity <= 0 or entry_price <= 0 or stop_distance <= 0:
            return 0.0, 0.0
        risk_usd = equity * self.effective_risk_pct / 100.0
        qty = risk_usd / stop_distance
        notional = qty * entry_price
        position_cap = equity * float(self.cfg.get("max_position_pct")
                                      or self.conf["max_position_pct"]) / 100.0
        notional = min(notional, position_cap, float(self.conf["max_notional_usd"]))
        if notional <= 0:
            return 0.0, 0.0
        return notional, risk_usd

    # -- the gate ------------------------------------------------------------ #

    def can_add(self, market: str) -> tuple[bool, str]:
        """Adding to an open position is how a loser becomes a disaster."""
        return False, (f"{market}: adding to an open position is refused "
                       f"(no doubling down, no averaging into a loser)")

    def can_enter(self, market: str, *, equity: float, positions: dict, prices: dict,
                  notional: float, stop_distance: float | None = None,
                  expected_edge_bps: float | None = None,
                  side: str = "long") -> tuple[bool, str]:
        """Whether this entry may be placed. (allowed, reason-if-not)."""
        equity = float(equity)
        positions = positions or {}
        notional = float(notional)

        if side != "long" and not self.conf.get("allow_short"):
            return self._refuse(market, f"{side} entry refused: this is a spot account, shorts are disabled")

        if self.state.get("kill_switch_tripped"):
            return self._refuse(market, "kill switch active -- "
                                f"{self.state.get('halted_reason') or 'new entries halted'}")

        if self._cooling_down():
            return self._refuse(market, f"cool-down until {self.ledger['cooldown_until']} -- "
                                f"{self.ledger.get('cooldown_reason')}")

        week_loss = self._weekly_loss_pct(equity)
        if week_loss >= float(self.conf["weekly_loss_limit_pct"]):
            return self._refuse(
                market, f"weekly loss limit: equity is {week_loss:.2f}% under the week's start "
                        f"(limit {float(self.conf['weekly_loss_limit_pct']):.1f}%)")

        day_loss = self._daily_loss_pct(equity)
        if day_loss >= float(self.conf["daily_loss_limit_pct"]):
            return self._refuse(
                market, f"daily loss limit: equity is {day_loss:.2f}% under the day's start "
                        f"(limit {float(self.conf['daily_loss_limit_pct']):.1f}%)")

        if day_loss > 0 and day_loss >= float(self.conf["cooldown_daily_loss_pct"]):
            self._start_cooldown(f"equity fell {day_loss:.2f}% today "
                                 f"(cool-down trigger {float(self.conf['cooldown_daily_loss_pct']):.1f}%)")
            return self._refuse(market, f"cool-down until {self.ledger['cooldown_until']} -- "
                                f"{self.ledger.get('cooldown_reason')}")

        booked = self.ledger["sessions"].setdefault(self.day, {})
        if market in booked:
            if booked[market].get("result") == "loss":
                return self._refuse(market, "revenge block: this market already lost today -- "
                                    "done for the day, no second attempt")
            return self._refuse(market, "one entry per market per session: this market has "
                                "already been traded today")

        streak = int(self.ledger.get("consecutive_losses") or 0)
        if streak >= int(self.conf["cooldown_streak"]):
            return self._refuse(market, f"{streak} consecutive losing trades -- the whole book "
                                "is done for the day")

        if market in positions:
            return False, self.can_add(market)[1]

        if len(positions) >= int(self.cfg.get("max_open_positions")
                                 or self.conf["max_open_positions"]):
            return self._refuse(market, f"already at max_open_positions="
                                f"{self.cfg.get('max_open_positions') or self.conf['max_open_positions']}")

        if notional > float(self.conf["max_notional_usd"]) + 1e-6:
            return self._refuse(market, f"per-trade notional cap: ${notional:,.2f} is above "
                                f"${float(self.conf['max_notional_usd']):,.2f}")

        gross_after = _gross(positions, prices) + notional
        exposure_cap = equity * float(self.conf["max_exposure_pct"]) / 100.0
        if gross_after > exposure_cap + 1e-6:
            return self._refuse(market, f"exposure cap: gross would be ${gross_after:,.2f} "
                                f"({gross_after / equity * 100:.1f}% of equity) above the "
                                f"{float(self.conf['max_exposure_pct']):.0f}% cap")

        edge = (float(self.conf["assumed_edge_bps"]) if expected_edge_bps is None
                else float(expected_edge_bps))
        if edge < self.costs.round_trip_bps:
            if not self.conf.get("measurement_mode"):
                return self._refuse(
                    market, f"expected edge {edge:.0f} bps is below the "
                            f"{self.costs.round_trip_bps:.0f} bps round-trip cost -- the trade "
                            "cannot pay for itself")
            # Measurement mode is an explicit owner instruction, not a run-time
            # escape hatch: the cost is still charged to the P&L, and the daily
            # line labels the lane so nobody can read it as an edge claim.
            if self.log is not None:
                self.log(f"MEASUREMENT MODE {market}: edge {edge:.0f} bps below the "
                         f"{self.costs.round_trip_bps:.0f} bps cost -- booked anyway, "
                         "cost charged")

        round_trip = self.costs.round_trip_cost(notional)
        risk_budget = max(equity * self.effective_risk_pct / 100.0, 0.0)
        allowed_cost = risk_budget * float(self.conf["max_cost_pct_of_risk"]) / 100.0
        if risk_budget > 0 and round_trip > allowed_cost + 1e-9:
            return self._refuse(
                market, f"round-trip cost ${round_trip:,.2f} is more than "
                        f"{float(self.conf['max_cost_pct_of_risk']):.0f}% of the "
                        f"${risk_budget:,.2f} risk budget")

        return True, ""

    # -- recording ----------------------------------------------------------- #

    def note_entry(self, market: str, *, risk_pct: float, notional: float,
                   side: str = "long") -> None:
        """Book the session entry BEFORE the order goes out.

        Booking first is deliberate: if the order fails or the process dies, the
        market stays marked as traded for the day rather than being retried.
        """
        booked = self.ledger["sessions"].setdefault(self.day, {})
        booked[market] = {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "side": side,
            "notional": round(float(notional), 2),
            "risk_pct": round(float(risk_pct), 4),
            "result": "open",
        }
        self.ledger["entries_total"] = int(self.ledger.get("entries_total") or 0) + 1

    def net_pnl(self, entry_price: float | None, exit_price: float | None,
                qty: float) -> float | None:
        """Realised P&L after the engine's costs, not the broker's gross number."""
        if entry_price is None or exit_price is None:
            return None
        qty = float(qty)
        gross = (float(exit_price) - float(entry_price)) * qty
        entry_notional = abs(float(entry_price) * qty)
        return gross - self.costs.round_trip_cost(entry_notional)

    def record_exit(self, market: str, pnl_net: float | None) -> None:
        """A closed trade updates the revenge, streak and cool-down rules.

        A trade whose result cannot be read is treated as a loss: fail closed.
        """
        booked = self.ledger["sessions"].setdefault(self.day, {})
        rec = booked.setdefault(market, {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                         "side": "long", "notional": 0.0,
                                         "risk_pct": self.effective_risk_pct})
        lost = pnl_net is None or float(pnl_net) < 0
        rec["result"] = "loss" if lost else "win"
        rec["pnl"] = None if pnl_net is None else round(float(pnl_net), 2)

        if lost:
            losses = int(self.ledger.get("consecutive_losses") or 0) + 1
            self.ledger["consecutive_losses"] = losses
            # The risk ceiling only ever moves down. The next size cannot be larger
            # than the size that just lost, even if the config asks for more.
            self.ledger["risk_cap_pct"] = min(
                float(self.ledger.get("risk_cap_pct") or self.requested_risk_pct),
                float(rec.get("risk_pct") or self.requested_risk_pct))
            if losses >= int(self.conf["cooldown_streak"]):
                self._start_cooldown(f"{losses} consecutive losing trades across the book")
        else:
            self.ledger["consecutive_losses"] = 0

    # -- helpers ------------------------------------------------------------- #

    def refusals_today(self) -> list[str]:
        return [r["reason"] for r in self.ledger.get("refusals") or []
                if r.get("day") == self.day]

    def _refuse(self, market: str, reason: str) -> tuple[bool, str]:
        rec = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "day": self.day, "market": market, "reason": reason}
        refusals = self.ledger.setdefault("refusals", [])
        refusals.append(rec)
        self.ledger["refusals"] = refusals[-200:]
        if self.log is not None:
            self.log(f"REFUSE {market}: {reason}")
        return False, reason

    def _cooling_down(self) -> bool:
        until = self.ledger.get("cooldown_until")
        return bool(until) and self.day < str(until)

    def _start_cooldown(self, reason: str) -> None:
        until = (date.fromisoformat(self.day)
                 + timedelta(days=int(self.conf["cooldown_days"]))).isoformat()
        self.ledger["cooldown_until"] = until
        self.ledger["cooldown_reason"] = reason
        self.ledger["consecutive_losses"] = 0
        if self.log is not None:
            self.log(f"COOL-DOWN: new entries halted until {until} -- {reason}")

    def _daily_loss_pct(self, equity: float) -> float:
        start = float(self.state.get("day_start_equity") or equity)
        if start <= 0:
            return 0.0
        return max(0.0, (start - float(equity)) / start * 100.0)

    def _weekly_loss_pct(self, equity: float) -> float:
        start = float(self.ledger.get("week_start_equity") or equity)
        if start <= 0:
            return 0.0
        return max(0.0, (start - float(equity)) / start * 100.0)


def _gross(positions: dict, prices: dict) -> float:
    total = 0.0
    for sym, book in (positions or {}).items():
        qty = abs(float(book.get("qty") or 0.0))
        px = float(prices.get(sym) or book.get("entry_price") or 0.0)
        total += qty * px
    return total


# --------------------------------------------------------------------------- #
# Rule plug-in point
# --------------------------------------------------------------------------- #

def active_strategy(cfg: dict) -> str | None:
    """Name of the enabled rule module, or None when every flag is off."""
    flags = {**ENGINE_DEFAULTS["strategies"],
             **((cfg.get("engine") or {}).get("strategies") or {})}
    enabled = [name for name in RULE_NAMES if flags.get(name)]
    if len(enabled) > 1:
        raise ValueError(f"enable at most one engine rule, got {enabled}")
    return enabled[0] if enabled else None


def rule_edge_bps(cfg: dict, name: str | None) -> float | None:
    """The edge a rule claims for itself, or None for the legacy lane.

    None means "use the engine's conservative assumed edge" -- the legacy trend
    lane has no per-trade edge estimate, and inventing one from its own past
    would be look-ahead.
    """
    if not name:
        return None
    from rules_orb_crt import RULE_EDGE_BPS

    params = cfg.get("params") or {}
    return float(params.get("expected_edge_bps", RULE_EDGE_BPS.get(name, 0.0)))
