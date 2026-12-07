#!/usr/bin/env python3
"""What R1,000 a month actually does: the measured path, scaled to rand.

`research/index_core.py` measures the plan in US dollars. The owner of this repo
pays in rand, so this script answers the only question he asked after reading it:
*what does R1,000 a month turn into, honestly?*

It computes three things and nothing else:

  1. The measured run. R1,000 a month into URTH on the first session of every
     month, 2017-01 -> 2026-11, at 5 bps per side, converted at the rate below.
     This is history, not a forecast.
  2. Cost sensitivity on the same path. A broker that charges 50 bps or 100 bps
     all-in per purchase is not a rounding error at this size.
  3. Forward arithmetic at two rates: the good end of the measured range and a
     pessimistic 6% a year. This is a calculator, not a prediction, and it is
     labelled as such in docs/PLAYBOOK.md section 7.

The rand/dollar rate is a single dated spot rate. It is the one soft number in
here: he pays rand, the fund trades dollars, and nobody knows next year's rate.

    python research/rand_plan.py
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from index_core import dca, load, slice_  # noqa: E402

OUT = HERE / "results"

#: ZAR per USD, spot, 7 December 2026 (xe.com / Wise / marketscreener all
#: quoted 17.35-17.42 that morning; 17.40 is the middle of that band).
FX_ZAR_PER_USD = 17.40
RAND_PER_MONTH = 1_000.0
USD_PER_MONTH = round(RAND_PER_MONTH / FX_ZAR_PER_USD, 2)

WINDOW = ("2017-01-01", "2026-11-30")   # same window as PLAYBOOK section 4
COSTS_BPS = [5.0, 25.0, 50.0, 100.0]
FORWARD_RATES = [0.06, 0.1273]          # pessimistic, and the measured good end
YEARS = [5, 10, 20]


def annuity(monthly: float, annual_pct: float, years: int) -> dict:
    """Money paid in, and value at the end, for a monthly contribution."""
    r = (1.0 + annual_pct) ** (1.0 / 12.0) - 1.0
    months = years * 12
    value = monthly * (((1.0 + r) ** months - 1.0) / r) if r else monthly * months
    return {"years": years, "paid_in": round(monthly * months, 2),
            "value": round(value, 2)}


def monthly_fee(per_ticket: float) -> float:
    """What a flat per-ticket fee costs in a year of monthly buying."""
    return per_ticket * 12.0


def main() -> int:
    # `close` in the cache is already the dividend-adjusted series (fetch_equity
    # rewrites the panel onto the total-return basis).
    close = load("URTH")["close"]
    s = slice_(close, *WINDOW)
    measured = dca(s, amount=USD_PER_MONTH)

    lines: list[str] = []
    add = lines.append
    add("# R1,000 a month, in rand\n")
    add(f"Rate used: **R{FX_ZAR_PER_USD:.2f} per US$1**, spot on 7 December 2026, "
        f"so R{RAND_PER_MONTH:,.0f} = **${USD_PER_MONTH:,.2f}** a month.")
    add("Regenerate with `python research/rand_plan.py`. Source data: URTH daily, "
        "dividend-adjusted, from `research/fetch_equity.py`.\n")

    add("## 1. The measured run (history, not a forecast)\n")
    add(f"R{RAND_PER_MONTH:,.0f} on the first session of every month, "
        f"{WINDOW[0]} to {WINDOW[1]}, 5 bps per side:\n")
    add("| | Value |")
    add("|---|---|")
    add(f"| Months bought | {measured['months']} |")
    add(f"| Paid in | R{measured['total_invested'] * FX_ZAR_PER_USD:,.0f} "
        f"(${measured['total_invested']:,.0f}) |")
    add(f"| Worth at the end | R{measured['final_value'] * FX_ZAR_PER_USD:,.0f} "
        f"(${measured['final_value']:,.0f}) |")
    add(f"| Profit | R{measured['profit'] * FX_ZAR_PER_USD:,.0f} |")
    add(f"| Money-weighted return | **{measured['money_weighted_cagr'] * 100:.2f}% a year** |")
    add(f"| Worst paper gap to money paid in | "
        f"{measured['worst_gap_to_contributions_pct']:+.1f}% "
        f"({measured['worst_gap_date']}) |")
    if measured["worst_gap_contributions"] is not None:
        gap = (measured["worst_gap_value"] - measured["worst_gap_contributions"])
        add(f"| That gap on the day, in rand | paid in "
            f"R{measured['worst_gap_contributions'] * FX_ZAR_PER_USD:,.0f}, "
            f"paper book said R{measured['worst_gap_value'] * FX_ZAR_PER_USD:,.0f} "
            f"(a hole of R{abs(gap) * FX_ZAR_PER_USD:,.0f}) |")
    add("")

    add("## 2. What a broker's cut does to the same run\n")
    add("Same months, same fund, only the cost per purchase changes. "
        f"At ${USD_PER_MONTH:,.2f} a month the fee is small in rand and large "
        "in percentage terms:\n")
    add("| Cost per purchase | Money-weighted | Worth at end | Fees paid |")
    add("|---|---|---|---|")
    for bps in COSTS_BPS:
        d = dca(s, amount=USD_PER_MONTH, cost_bps=bps)
        fees = d["total_invested"] * bps / 10_000.0
        add(f"| {bps / 100:.2f}% | {d['money_weighted_cagr'] * 100:.2f}% a year | "
            f"R{d['final_value'] * FX_ZAR_PER_USD:,.0f} | "
            f"R{fees * FX_ZAR_PER_USD:,.0f} |")
    add("")
    add("A fixed fee per ticket is the one case where buying every third month "
        "(R3,000 a time) helps: it cuts three tickets a quarter to one. A "
        "percentage fee costs the same either way.\n")

    add("## 3. Forward arithmetic (a calculator, not a prediction)\n")
    add("R1,000 added every month, no lump sum, nothing sold:\n")
    add("| Years | Paid in | At 6% a year | At 12.73% a year |")
    add("|---|---|---|---|")
    for y in YEARS:
        p = annuity(RAND_PER_MONTH, FORWARD_RATES[0], y)
        g = annuity(RAND_PER_MONTH, FORWARD_RATES[1], y)
        add(f"| {y} | R{p['paid_in']:,.0f} | R{p['value']:,.0f} | R{g['value']:,.0f} |")
    add("")
    add("The 12.73% column is the measured 2017-2026 run repeated into the "
        "future. It will not repeat. The 6% column is a bad decade. "
        "Both are there so the plan is never sold on the good one.")
    add("")

    add("## 4. Fixed fee per ticket: the one case where batching helps\n")
    add("Pure arithmetic on R1,000 a month (R12,000 a year). A percentage fee "
        "costs the same however you batch; a flat fee per ticket does not:\n")
    add("| Fee per ticket | Monthly (12 buys) | Quarterly (4) | Once a year (1) |")
    add("|---|---|---|---|")
    for fee in (0.0, 10.0, 25.0, 50.0):
        add(f"| R{fee:,.0f} | R{monthly_fee(fee):,.0f} a year "
            f"({monthly_fee(fee) / 12_000 * 100:.2f}% of what you add) | "
            f"R{fee * 4:,.0f} ({fee * 4 / 12_000 * 100:.2f}%) | "
            f"R{fee:,.0f} ({fee / 12_000 * 100:.2f}%) |")
    add("")
    add("Above about R10 a ticket, buying every third month and putting in "
        "R3,000 is worth more than any strategy change in this repo.")
    add("")

    OUT.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines) + "\n"
    (OUT / "report_rand_plan.md").write_text(text)
    print(text)
    print("wrote research/results/report_rand_plan.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
