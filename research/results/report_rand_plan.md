# R1,000 a month, in rand

Rate used: **R17.40 per US$1**, spot on 7 December 2026, so R1,000 = **$57.47** a month.
Regenerate with `python research/rand_plan.py`. Source data: URTH daily, dividend-adjusted, from `research/fetch_equity.py`.

## 1. The measured run (history, not a forecast)

R1,000 on the first session of every month, 2017-01-01 to 2026-11-30, 5 bps per side:

| | Value |
|---|---|
| Months bought | 119 |
| Paid in | R118,997 ($6,839) |
| Worth at the end | R229,446 ($13,187) |
| Profit | R110,449 |
| Money-weighted return | **12.73% a year** |
| Worst paper gap to money paid in | -19.5% (2020-03-23) |
| That gap on the day, in rand | paid in R38,999, paper book said R31,407 (a hole of R7,592) |

## 2. What a broker's cut does to the same run

Same months, same fund, only the cost per purchase changes. At $57.47 a month the fee is small in rand and large in percentage terms:

| Cost per purchase | Money-weighted | Worth at end | Fees paid |
|---|---|---|---|
| 0.05% | 12.73% a year | R229,446 | R59 |
| 0.25% | 12.69% a year | R228,987 | R297 |
| 0.50% | 12.64% a year | R228,413 | R595 |
| 1.00% | 12.55% a year | R227,265 | R1,190 |

A fixed fee per ticket is the one case where buying every third month (R3,000 a time) helps: it cuts three tickets a quarter to one. A percentage fee costs the same either way.

## 3. Forward arithmetic (a calculator, not a prediction)

R1,000 added every month, no lump sum, nothing sold:

| Years | Paid in | At 6% a year | At 12.73% a year |
|---|---|---|---|
| 5 | R60,000 | R69,486 | R81,763 |
| 10 | R120,000 | R162,473 | R230,614 |
| 20 | R240,000 | R453,439 | R994,946 |

The 12.73% column is the measured 2017-2026 run repeated into the future. It will not repeat. The 6% column is a bad decade. Both are there so the plan is never sold on the good one.

## 4. Fixed fee per ticket: the one case where batching helps

Pure arithmetic on R1,000 a month (R12,000 a year). A percentage fee costs the same however you batch; a flat fee per ticket does not:

| Fee per ticket | Monthly (12 buys) | Quarterly (4) | Once a year (1) |
|---|---|---|---|
| R0 | R0 a year (0.00% of what you add) | R0 (0.00%) | R0 (0.00%) |
| R10 | R120 a year (1.00% of what you add) | R40 (0.33%) | R10 (0.08%) |
| R25 | R300 a year (2.50% of what you add) | R100 (0.83%) | R25 (0.21%) |
| R50 | R600 a year (5.00% of what you add) | R200 (1.67%) | R50 (0.42%) |

Above about R10 a ticket, buying every third month and putting in R3,000 is worth more than any strategy change in this repo.

