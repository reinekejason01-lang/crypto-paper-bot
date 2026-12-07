# The benchmark, measured: what just owning an index does

_Generated 2026-12-07T09:59:49+00:00 · source: Yahoo Finance public chart JSON, dividend/split adjusted (research/fetch_equity.py) · 5 bps per side._

This is the side of the comparison every rule-based lane in this repo has to beat.
Nothing here is fitted: there are no parameters to tune, so there is no in-sample
window to overfit. The only choice is *which* index, and the numbers below are shown
for all three over the same dates so that choice is visible rather than hidden.

## Same window as the equity lane walk-forward (2003-05-27 → 2026-11-30)

| Ticker | CAGR | Sharpe | Max drawdown | Months positive | Worst year |
|---|---|---|---|---|---|
| SPY | +11.06% | 0.66 | -55.19% | 67% | -36.8% |
| QQQ | +15.02% | 0.76 | -53.40% | 62% | -41.7% |
| URTH | +11.70% | 0.74 | -34.01% | 69% | -18.0% |

Cross-check: the equity lane report quotes **11.06%** a year for SPY over this window.
The SPY row above is computed from the same cached Yahoo series by an independent
routine, so if the two agree the comparison in that report is reproducible.

## Three separate decades (SPY)

| Window | CAGR | Sharpe | Max drawdown | Worst year | Years positive |
|---|---|---|---|---|---|
| 1993-01-29..2002-12-31 | +9.15% | 0.57 | -47.52% | -21.6% | 7/10 |
| 2003-01-01..2012-12-31 | +6.67% | 0.42 | -55.19% | -36.8% | 9/10 |
| 2013-01-01..2026-11-30 | +14.19% | 0.87 | -33.72% | -18.2% | 12/14 |

Read this row by row before believing any single headline number, including the good
one. The same asset produced a lost decade and a boom decade. A return quoted without
its window is a sales pitch.

## Last ten years, by ticker (2017-01-01 → 2026-11-30)

| Ticker | CAGR | Volatility | Sharpe | Max drawdown | Worst month | Months positive |
|---|---|---|---|---|---|---|
| SPY | +14.39% | 18.2% | 0.83 | -33.72% | -12.5% | 69% |
| QQQ | +19.57% | 23.1% | 0.89 | -35.12% | -13.6% | 65% |
| URTH | +12.38% | 17.4% | 0.76 | -34.01% | -13.1% | 70% |

## Monthly automatic buying of US$1,000, first session of each month

| Ticker | Buys | Paid in | Worth at end | Money-weighted | Worst gap to money paid in |
|---|---|---|---|---|---|
| SPY | 119 | $119,000 | $252,359 | +14.52%/yr | -14.5% (2020-03-23) |
| QQQ | 119 | $119,000 | $305,444 | +18.11%/yr | -4.9% (2018-12-24) |
| URTH | 119 | $119,000 | $229,451 | +12.73%/yr | -19.5% (2020-03-23) |

The money-weighted figure is lower than the buy-and-hold CAGR in every row. That is not
a flaw in the strategy: most of the money arrives late, so it earns the later, weaker
returns. It is the honest number for someone adding a salary to an account each month.

## The cost of trying to time it (2017-2026)

| Ticker | Hold | Miss 10 best days | Miss 20 | Miss 30 |
|---|---|---|---|---|
| SPY | +14.39% | +7.21% | +3.63% | +0.81% |
| URTH | +12.38% | +5.79% | +2.55% | -0.09% |

A timing rule has to dodge the bad days *and* be present for the good ones. Missing a
handful of the best sessions costs more than most people make in a decade of clever
entries. This is the measured argument for buying on a fixed date and doing nothing.

## What he would have had to sit through (SPY, full history)

| Peak | Trough | Depth | Back to even | Months under water |
|---|---|---|---|---|
| 2007-10-15 | 2009-03-09 | -55.2% | 2012-08-16 | 58.0 |
| 2000-03-27 | 2002-10-09 | -47.5% | 2006-10-26 | 79.0 |
| 2020-02-20 | 2020-03-23 | -33.7% | 2020-08-07 | 5.6 |

_Pulled 2026-12-07T09:59:49+00:00. Yahoo revises late bars slightly, so a later pull can move a borderline month by one; the script, not this page, is authoritative._
