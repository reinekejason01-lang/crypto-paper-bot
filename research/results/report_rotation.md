# Cross-sectional rotation study

> **Scope:** this report is the **12-asset** universe run. Re-running the same rules on a
> 28-asset universe cut the out-of-sample return from +25.5% to about +5.5%, which shows how
> much of that number was universe luck. See [`report_reliability.md`](report_reliability.md)
> for the full comparison, the risk-managed variants, and the survivorship-bias warning.

_Generated 2026-12-06T10:22:04+00:00_

- Universe: 12 assets (ADA/USD, ATOM/USD, AVAX/USD, BCH/USD, BTC/USD, DOGE/USD, DOT/USD, ETH/USD, LINK/USD, LTC/USD, SOL/USD, XRP/USD)
- In-sample: 2017-01-01 → 2022-12-31 (parameters chosen here)
- Out-of-sample: 2023-01-01 → 2026-11-30 (touched once)
- Costs: 25 bps per side on turnover (Alpaca taker, tier 1)
- Rule: rank by trailing return, hold the top K that are above their 200-day average, equally weighted, rebalance weekly or monthly, trade at the next open

## The gate

**47.8% of months profitable (<50%)**

## All parameter sets

| top K | lookback | rebalance | IS CAGR | IS Sharpe | IS DD | OOS CAGR | OOS Sharpe | OOS DD | OOS months + |
|---|---|---|---|---|---|---|---|---|---|
| 3 | 30d | 7d | 102.49% | 1.27 | -84.72% | 32.46% | 0.77 | -51.78% | 45.7% |
| 3 | 90d | 7d | 101.16% | 1.25 | -85.18% | 25.77% | 0.68 | -56.00% | 47.8% |
| 5 | 30d | 7d | 116.55% | 1.35 | -84.18% | 25.51% | 0.68 | -54.01% | 47.8% |
| 5 | 90d | 7d | 111.30% | 1.32 | -85.02% | 21.29% | 0.62 | -56.88% | 47.8% |
| 3 | 30d | 30d | 104.67% | 1.29 | -79.72% | 13.09% | 0.50 | -48.90% | 47.8% |
| 3 | 90d | 30d | 103.67% | 1.30 | -78.26% | 22.38% | 0.64 | -62.49% | 50.0% |
| 5 | 30d | 30d | 107.85% | 1.32 | -77.99% | -0.20% | 0.26 | -63.34% | 47.8% |
| 5 | 90d | 30d | 102.73% | 1.28 | -78.19% | 4.57% | 0.36 | -64.52% | 45.7% |

## Selected configuration, all windows

`{"look": 30, "rebal": 7, "top_k": 5, "trend_n": 200}`

| Window | CAGR | Sharpe | Max DD | Trades | Win% | Exposure | Turnover/yr | Months + | Worst streak | Avg month |
|---|---|---|---|---|---|---|---|---|---|---|
| In-sample | 116.55% | 1.35 | -84.18% | 290 | 76.9% | 80% | 1797.56x | 45.1% | 10 | 10.71% |
| Out-of-sample | 25.51% | 0.68 | -54.01% | 356 | 62.1% | 84% | 58.18x | 47.8% | 8 | 4.15% |
| Full | 75.90% | 1.14 | -84.18% | 646 | 68.7% | 88% | 3622.74x | 45.8% | 10 | 8.16% |

## Income view (out of sample, after costs)

| Metric | Value |
|---|---|
| Average month | +4.15% |
| Median month | +0.00% |
| Months profitable | 47.8% |
| Worst / best month | -32.16% / +125.63% |
| Trades per year | 91.0 |
| Income on $1,000 | +41.51 USD/month |
| Income on R10,000 | +415.11 ZAR/month |
| Income on $1,000 (year) | +629.16 USD/year |
| Income on R10,000 (year) | +6291.65 ZAR/year |

## Benchmarks over the same windows

- Equal-weight buy & hold of the universe: 17.15% a year OOS, 57.65% full period
- BTC buy & hold: 38.61% a year OOS

## Out-of-sample by calendar year

| Year | Return |
|---|---|
| 2023 | 147.22% |
| 2024 | 37.40% |
| 2025 | 3.53% |
| 2026 | -37.14% |

## Survivorship bias — read this before believing any of it

The universe is assets that are **still listed today**. Every coin here survived. Assets that went to zero (LUNA, FTT and others) are not in the data, so the rotation never had the chance to buy them. That flatters results in both windows and cannot be fixed with the data available from this venue. Treat the numbers as an upper bound.
