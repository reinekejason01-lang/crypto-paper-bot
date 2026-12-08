"""Fail-closed drawdown guard and exposure cap.

This module decides only two things: whether equity has fallen far enough from
its peak that new positions must stop, and whether a proposed order would breach
the declared risk frame. It contains no strategy logic and never places an order.

Fail-closed rule: if the peak equity stored in the state file cannot be read as
a positive number, the caller must not trade. `read_peak` raises `GuardError`
for exactly that case; absent peak (a fresh or pre-upgrade book) is not an
error, it is seeded from current equity.
"""

from __future__ import annotations

#: Equity may fall this far from the peak before new entries stop.
KILL_DRAWDOWN_PCT = 12.0


class GuardError(RuntimeError):
    """The guard cannot trust the book, so nothing may be opened."""


def read_peak(state: dict, equity: float) -> float:
    """Return the running peak equity, seeding or raising the peak on `state`.

    Raises GuardError when a stored peak exists but is not a usable number.
    """
    equity = float(equity)
    if equity != equity:                      # NaN in, NaN out -- never trade on it
        raise GuardError("equity is not a number")
    raw = state.get("peak_equity")
    if raw is None or raw == "":
        peak = equity
    else:
        try:
            peak = float(raw)
        except (TypeError, ValueError) as exc:
            raise GuardError(f"peak_equity {raw!r} is not a number") from exc
        if not (peak > 0.0):
            raise GuardError(f"peak_equity {raw!r} is not positive")
    peak = max(peak, equity)
    state["peak_equity"] = peak
    return peak


def drawdown_pct(peak: float, equity: float) -> float:
    """How far equity sits below the peak, in percent (0 when at or above it)."""
    if peak is None or peak <= 0:
        return 0.0
    return max(0.0, (float(peak) - float(equity)) / float(peak) * 100.0)


def evaluate(state: dict, equity: float) -> tuple[bool, float, str | None]:
    """Apply the drawdown rule. Returns (halted, drawdown_pct, reason).

    Engages the kill switch once and leaves the reason in the state file so the
    summary and the journal both quote the same sentence.
    """
    peak = read_peak(state, equity)
    dd = drawdown_pct(peak, equity)
    if dd > KILL_DRAWDOWN_PCT:
        if not state.get("halted_reason") or state.get("halted_reason", "").startswith("daily loss"):
            state["halted_reason"] = (
                f"drawdown kill switch: equity ${float(equity):,.2f} is {dd:.2f}% under peak "
                f"${peak:,.2f} (limit {KILL_DRAWDOWN_PCT:.0f}%)")
        state["kill_switch_tripped"] = True
    return bool(state.get("kill_switch_tripped")), dd, state.get("halted_reason")


def caps(cfg: dict) -> tuple[float, float]:
    """(max gross exposure %, max worst-case stop loss %) implied by the config.

    Gross exposure cannot exceed every slot filled at the per-position cap. The
    worst-case loss -- every stop hit at once -- cannot exceed the account's own
    daily loss limit, which is the number the risk frame is built around.
    """
    max_pos = float(cfg.get("max_open_positions") or 0)
    gross = max_pos * float(cfg.get("max_position_pct") or 0.0)
    risk = float(cfg.get("daily_loss_limit_pct") or 0.0)
    return gross, risk


def _gross(positions: dict, prices: dict) -> float:
    total = 0.0
    for sym, book in (positions or {}).items():
        qty = abs(float(book.get("qty") or 0.0))
        px = float(prices.get(sym) or book.get("entry_price") or 0.0)
        total += qty * px
    return total


def _worst_case(positions: dict, prices: dict) -> float:
    """Sum of what every open position loses if all stops hit at once."""
    total = 0.0
    for sym, book in (positions or {}).items():
        qty = abs(float(book.get("qty") or 0.0))
        px = float(prices.get(sym) or book.get("entry_price") or 0.0)
        stop = float(book.get("stop") or 0.0)
        total += qty * max(px - stop, 0.0) if stop else qty * px
    return total


def check_order(equity: float, positions: dict, prices: dict, symbol: str,
                notional: float, cfg: dict) -> tuple[bool, str]:
    """Whether one more position may be opened. (ok, reason-if-not)."""
    equity = float(equity)
    if equity <= 0:
        return False, "equity is not positive"
    if symbol in (positions or {}):
        return False, f"{symbol} is already held"
    if len(positions or {}) >= int(cfg.get("max_open_positions") or 0):
        return False, f"already at max_open_positions={cfg.get('max_open_positions')}"

    gross_cap_pct, risk_cap_pct = caps(cfg)
    gross_after = _gross(positions, prices) + float(notional)
    if gross_after > equity * gross_cap_pct / 100.0 + 1e-6:
        return False, (f"gross exposure would be ${gross_after:,.2f} "
                       f"({gross_after / equity * 100:.1f}%) above the "
                       f"{gross_cap_pct:.0f}% cap")
    risk_after = _worst_case(positions, prices) + equity * float(cfg["risk_per_trade_pct"]) / 100.0
    if risk_after > equity * risk_cap_pct / 100.0 + 1e-6:
        return False, (f"worst-case loss would be {risk_after / equity * 100:.2f}% "
                       f"above the {risk_cap_pct:.0f}% cap")
    return True, ""


# --------------------------------------------------------------------------- #
# The deployment gate the strategy document names in section 12
# --------------------------------------------------------------------------- #

#: A book below this profit factor does not get deployed, whatever its equity curve.
MIN_PROFIT_FACTOR = 1.15


def profit_factor(pnls) -> float | None:
    """Gross wins over gross losses from net P&L results.

    ``None`` when there are no losses yet: a book with no losing trade has no
    meaningful profit factor, and reporting infinity would be a lie told by
    arithmetic.
    """
    wins = sum(float(p) for p in pnls if float(p) > 0)
    losses = -sum(float(p) for p in pnls if float(p) < 0)
    if losses <= 0:
        return None
    return wins / losses


def profit_factor_ok(pnls, minimum: float = MIN_PROFIT_FACTOR) -> tuple[bool, float | None]:
    """(clears the gate, profit factor). No losses recorded is not a pass."""
    pf = profit_factor(pnls)
    return (pf is not None and pf >= float(minimum)), pf
