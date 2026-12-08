"""What a US100 round trip costs on this demo, in bps and in R.

The ETF figure this project measured was 4 bps of notional. A Pepperstone index
CFD is spread-only: no commission, no exchange fee, no SEC fee -- the spread is
the whole cost, charged once per round trip (in on the ask, out on the bid).

Two numbers are needed and they come from different places:

* the spread, in index points. Pepperstone publishes it: NAS100, minimum 1 and
  average 1, identical on Razor and Standard, with no commission on index CFDs.
* the index level, to turn points into bps. That is fetched, not assumed.

When the demo feed has produced samples (``paper/ctrader_spread.jsonl``), the
measured median replaces the published figure and the report says so. Until the
Open API application clears Spotware's review there are no samples, and the
report says that too instead of presenting the published number as measured.

    python research/ctrader_cost.py
"""

from __future__ import annotations

import argparse
import json
import statistics
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import cost_model

OUT_JSON = Path("research/results/ctrader_cost.json")
OUT_MD = Path("research/results/report_ctrader_cost.md")
SPREAD_LOG = Path("paper/ctrader_spread.jsonl")

#: Pepperstone's published NAS100 spread, in index points, retrieved 2026-12-08.
#: "US100 | 1 | 1 | 1 | 1" on https://pepperstone.com/en/markets/indices/index-fees
PUBLISHED = {
    "symbol": "NAS100",
    "min_points": 1.0,
    "avg_points": 1.0,
    "source": "https://pepperstone.com/en/markets/indices/index-fees",
    "retrieved": "2026-12-08",
}

#: "We don't charge commission on index CFDs" -- the same page, and the Costs and
#: Charges schedule: "the commission on index ... markets are reflected in the
#: spread with no separate commission charge".
COMMISSION_FREE = [
    "https://pepperstone.com/en/markets/indices/index-fees",
    ("https://eu-assets.contentstack.com/v3/assets/bltd74737b907a31bbb/"
     "blta2d7108dd719db16/CostsandCharges_V09.2026.pdf"),
]

ETF_BPS = cost_model.DEFAULT_ROUND_TRIP_BPS
FLOOR_PCT = cost_model.US100_RISK_FLOOR_PCT
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/%5ENDX?interval=1d&range=5d"
UA = "Mozilla/5.0 (cost report; one request)"


def measured_spread(path: Path = SPREAD_LOG) -> dict:
    values, points = [], []
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                rec = json.loads(line)
                values.append(float(rec["spread_bps"]))
                points.append(float(rec["spread_points"]))
            except (ValueError, KeyError, TypeError):
                continue
    if not values:
        return {"samples": 0, "median_bps": None, "max_bps": None,
                "median_points": None}
    return {"samples": len(values), "median_bps": round(statistics.median(values), 4),
            "max_bps": round(max(values), 4),
            "median_points": round(statistics.median(points), 4)}


def index_level(timeout: float = 20.0) -> float | None:
    """The last Nasdaq-100 cash close, used only to convert points into bps."""
    try:
        req = urllib.request.Request(YAHOO, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode())
        closes = payload["chart"]["result"][0]["indicators"]["quote"][0]["close"]
        usable = [float(c) for c in closes if c]
        return usable[-1] if usable else None
    except Exception:
        return None


def build(level: float | None, points: float, measured: dict) -> dict:
    bps_from_published = (points / level * 10_000.0) if level else None
    chosen = measured["median_bps"] if measured["samples"] else bps_from_published
    return {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "instrument": "Pepperstone US100 (Nasdaq-100 CFD, demo 5385798)",
        "spread_points": points,
        "index_level": level,
        "bps_published": None if bps_from_published is None else round(bps_from_published, 4),
        "bps_measured": measured["median_bps"],
        "bps_used": None if chosen is None else round(chosen, 4),
        "bps_basis": "measured demo feed" if measured["samples"] else "published spread, "
                     + ("fetched index level" if level else "no level available"),
        "measured": measured,
        "commission_bps": 0.0,
        "round_trip_bps": None if chosen is None else round(chosen, 4),
        "cost_in_r_at_floor": None if chosen is None else round(
            cost_model.cost_in_r(chosen, FLOOR_PCT), 5),
        "etf_reference": {"round_trip_bps": ETF_BPS,
                          "cost_in_r_at_floor": round(cost_model.cost_in_r(ETF_BPS, FLOOR_PCT), 5)},
        # H2's stress figure: the same trade with every cost doubled. A spread-only
        # instrument doubles to two points, which is what a bad print or a wider
        # session actually costs.
        "doubled_cost": {"round_trip_bps": None if chosen is None else round(chosen * 2, 4),
                         "cost_in_r_at_floor": None if chosen is None else round(
                             cost_model.cost_in_r(chosen * 2, FLOOR_PCT), 5)},
        "floor_pct": FLOOR_PCT,
        "sources": {"spread": PUBLISHED, "commission_free": COMMISSION_FREE},
    }


def render(res: dict) -> str:
    used = res["bps_used"]
    lines = [
        "# What US100 costs per trade, at the 0.25% floor",
        "",
        f"Generated {res['generated']}.",
        "",
        "## The answer",
        "",
    ]
    if used is None:
        lines += ["**Not measured yet.** The demo feed has produced no spread samples and the",
                  "index level could not be fetched, so no bps figure is stated here.",
                  "The published spread is 1 point; the conversion needs a price.", ""]
    else:
        lines += [
            f"* Pepperstone US100: **{res['spread_points']} point** spread, no commission.",
            f"* At an index level of **{res['index_level']:,.2f}** that is "
            f"**{used:.2f} bps** of notional per round trip.",
            f"* At the 0.25% stop floor, R is 25 bps of notional, so one trade costs "
            f"**{res['cost_in_r_at_floor']:.4f} R**.",
            f"* The measured ETF figure was {res['etf_reference']['round_trip_bps']:.0f} bps, "
            f"or **{res['etf_reference']['cost_in_r_at_floor']:.4f} R** per trade at the same "
            "floor.",
            f"* Doubled-cost stress: **{res['doubled_cost']['round_trip_bps']:.2f} bps**, "
            f"or **{res['doubled_cost']['cost_in_r_at_floor']:.4f} R** per trade at the same "
            "floor.",
            f"* Basis: {res['bps_basis']}.",
            "",
        ]
    lines += ["## How the number was arrived at", "",
              "A CFD pays the spread once per round trip: the entry crosses half of it and the",
              "exit the other half, which is the same thing as one full spread per trade. So the",
              "round-trip cost in bps is ``spread_points / index_level * 10,000`` and the cost in R",
              "is ``bps / (0.25 * 100)``.", ""]
    m = res["measured"]
    lines += ["## What is measured and what is published", ""]
    if m["samples"]:
        lines += [f"* Demo spread samples: **{m['samples']}**, median "
                  f"{m['median_bps']:.2f} bps, worst {m['max_bps']:.2f} bps.", ""]
    else:
        lines += ["* Demo spread samples: **none**. The Open API application is still in",
                  "  Spotware's review queue, so the lane has not been able to subscribe to",
                  "  US100 quotes; the figure above is the published spread at a fetched level,",
                  "  not a measurement from this account.", ""]
    lines += ["* Spread: Pepperstone's published table (NAS100 minimum 1, average 1; Razor",
              "  and Standard identical). Cite: " + PUBLISHED["source"] + ".",
              "* Commission: none on index CFDs. Cite: the same page, and the Costs and",
              "  Charges schedule " + COMMISSION_FREE[1] + ".",
              "* Index level: Yahoo ^NDX last close, fetched at run time and printed above.",
              "  A different level moves the bps figure proportionally, which is why it is",
              "  recorded instead of baked in.", ""]
    lines += ["## Both sources, and whether they agree", "",
              "| Claim | Primary | Second | Agree |", "| :--- | :--- | :--- | :--- |",
              "| NAS100 spread 1 point | Pepperstone index fees table | Pepperstone Costs and "
              "Charges PDF (spread is the cost) | yes |",
              "| No commission on index CFDs | Pepperstone index fees page | Pepperstone Costs "
              "and Charges PDF | yes |",
              "| 4 bps for the ETF lane | research/results/report_venue_cost.md | "
              "cost_model.DEFAULT_ROUND_TRIP_BPS | yes |",
              "",
              "Pepperstone publishes one spread figure per account type rather than a range, so",
              "there is no disagreement to reconcile between the two Pepperstone documents; the",
              "independent measured number is the demo feed, which is not available yet.", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="US100 cost per trade")
    ap.add_argument("--price", type=float, default=None, help="index level override")
    ap.add_argument("--spread-points", type=float, default=PUBLISHED["min_points"])
    args = ap.parse_args(argv)

    level = args.price if args.price else index_level()
    res = build(level, args.spread_points, measured_spread())
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(res, indent=2, sort_keys=True) + "\n")
    OUT_MD.write_text(render(res) + "\n")
    print(json.dumps({k: res[k] for k in ("index_level", "bps_used", "bps_basis",
                                         "cost_in_r_at_floor", "round_trip_bps")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
