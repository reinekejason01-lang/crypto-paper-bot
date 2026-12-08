# What US100 costs per trade, at the 0.25% floor

Generated 2026-12-08T07:27:04+00:00.

## The answer

* Pepperstone US100: **1.0 point** spread, no commission.
* At an index level of **26,454.18** that is **0.38 bps** of notional per round trip.
* At the 0.25% stop floor, R is 25 bps of notional, so one trade costs **0.0151 R**.
* The measured ETF figure was 4 bps, or **0.1600 R** per trade at the same floor.
* Doubled-cost stress: **0.76 bps**, or **0.0302 R** per trade at the same floor.
* Basis: published spread, fetched index level.

## How the number was arrived at

A CFD pays the spread once per round trip: the entry crosses half of it and the
exit the other half, which is the same thing as one full spread per trade. So the
round-trip cost in bps is ``spread_points / index_level * 10,000`` and the cost in R
is ``bps / (0.25 * 100)``.

## What is measured and what is published

* Demo spread samples: **none**. The Open API application is still in
  Spotware's review queue, so the lane has not been able to subscribe to
  US100 quotes; the figure above is the published spread at a fetched level,
  not a measurement from this account.

* Spread: Pepperstone's published table (NAS100 minimum 1, average 1; Razor
  and Standard identical). Cite: https://pepperstone.com/en/markets/indices/index-fees.
* Commission: none on index CFDs. Cite: the same page, and the Costs and
  Charges schedule https://eu-assets.contentstack.com/v3/assets/bltd74737b907a31bbb/blta2d7108dd719db16/CostsandCharges_V09.2026.pdf.
* Index level: Yahoo ^NDX last close, fetched at run time and printed above.
  A different level moves the bps figure proportionally, which is why it is
  recorded instead of baked in.

## Both sources, and whether they agree

| Claim | Primary | Second | Agree |
| :--- | :--- | :--- | :--- |
| NAS100 spread 1 point | Pepperstone index fees table | Pepperstone Costs and Charges PDF (spread is the cost) | yes |
| No commission on index CFDs | Pepperstone index fees page | Pepperstone Costs and Charges PDF | yes |
| 4 bps for the ETF lane | research/results/report_venue_cost.md | cost_model.DEFAULT_ROUND_TRIP_BPS | yes |

Pepperstone publishes one spread figure per account type rather than a range, so
there is no disagreement to reconcile between the two Pepperstone documents; the
independent measured number is the demo feed, which is not available yet.

