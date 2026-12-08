"""What a round trip costs on this venue, as a parameter with a measured default.

The number this replaces was 64 bps: 25 "fee" + 5 slippage + 4 spread, doubled,
written before the bot traded ETFs. It was a crypto-retail assumption and it was
never true here. Alpaca charges no commission on US-listed ETFs for self-directed
API accounts, the quoted spread on QQQ/SPY/GLD/DIA is one cent -- 0.13 to 0.27
bps at current prices -- and the only large measured cost is the gap through a
stop, 4 to 8 bps at the stop itself.

So one knob, in bps of notional for the whole round trip:

    1-2 bps   best case: limit exits, no stop gaps, no adverse fills
    4 bps     the default: entry crossing + expected stop gap + sell-side fees
    6-10 bps  a bad day
    64 bps    the old assumption, kept as a stress case so nothing is hidden

The sweep is deliberately unchanged: lowering cost to make trades appear would
be the one thing this whole exercise exists to avoid.

Sources and the full measurement are in research/results/report_venue_cost.md.
"""

from __future__ import annotations

from execution import Costs

#: Measured default: one cent of spread crossed twice, a typical stop gap and
#: the sell-side regulatory fees, rounded up. See the report for the arithmetic.
DEFAULT_ROUND_TRIP_BPS = 4.0

#: The old assumption, kept reachable.
STRESS_ROUND_TRIP_BPS = 64.0

#: Every level the evidence is reported at.
SWEEP = (1.0, 2.0, 4.0, 6.0, 10.0, STRESS_ROUND_TRIP_BPS)


def costs_for(round_trip_bps: float) -> Costs:
    """A Costs object that charges exactly ``round_trip_bps`` for the round trip.

    Split as slippage on both sides and no spread, so the number in the report
    and the number the engine charges are the same number -- no hidden doubling,
    no fee term to forget.
    """
    bps = float(round_trip_bps)
    if bps < 0:
        raise ValueError("round_trip_bps cannot be negative")
    return Costs(fee_bps=0.0, slip_bps=bps / 2.0, spread_bps=0.0)


def default_costs() -> Costs:
    return costs_for(DEFAULT_ROUND_TRIP_BPS)


# --------------------------------------------------------------------------- #
# US100 on Pepperstone: spread only, so the cost is the quote
# --------------------------------------------------------------------------- #

#: The stop floor the comparison is quoted at, in percent of notional.
US100_RISK_FLOOR_PCT = 0.25


def spread_bps(bid: float, ask: float) -> float:
    """The round-trip cost of a spread-only instrument, in bps of price.

    A CFD pays the spread once per round trip (in on the ask, out on the bid), so
    the quoted spread *is* the round-trip cost. No commission term: Pepperstone
    does not charge one on index CFDs.
    """
    bid, ask = float(bid), float(ask)
    if bid <= 0 or ask <= 0:
        raise ValueError(f"not a quote: bid {bid!r} ask {ask!r}")
    return (ask - bid) / bid * 10_000.0


def cost_in_r(round_trip_bps: float, risk_pct: float = US100_RISK_FLOOR_PCT) -> float:
    """The cost of one trade as a fraction of the R it is risking.

    R is ``risk_pct`` of notional, so a cost of ``bps`` of notional is
    ``bps / (risk_pct * 100)`` R. At the 0.25% floor that is bps / 25: the 4 bps
    ETF cost is 0.16R, and US100's ~0.4 bps spread is ~0.016R.
    """
    if float(risk_pct) <= 0:
        raise ValueError("risk_pct must be positive")
    return float(round_trip_bps) / (float(risk_pct) * 100.0)
