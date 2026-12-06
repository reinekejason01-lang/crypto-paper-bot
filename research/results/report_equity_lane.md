# Equity lane — can US index ETFs beat the crypto lanes after costs?

_Generated 2026-12-06T20:37:27+00:00_

- Universe: **13 liquid US ETFs** — SPY, QQQ, DIA, IWM plus the nine sector SPDRs (XLK, XLF, XLE, XLV, XLI, XLP, XLU, XLB, XLY), daily bars, dividend- and split-adjusted.
- Panel: **2000-05-26 → 2026-11-30**, 6,667 sessions. The panel starts in May 2000 because that is the first bar for IWM; SPY, QQQ, DIA and the sectors all have earlier history (SPY from 1993-01-29) but a cross-sectional study needs a common window.
- In-sample (parameters chosen here only): **2000-05-26 → 2016-12-31**
- Holdout (read once per configuration): **2017-01-01 → 2026-11-30** (9.9 years)
- Walk-forward (primary evidence): **re-fit every 3 years on the prior 3 years, trade the next 3 years, chain the curve** — 2003-05-27 → 2026-11-30, 8 folds, 23.5 years
- Costs: **5 bps per side** base case (10 bps round trip), stressed at **10 and 20 bps per side**. These are assumptions for a retail account. What is assumed and not proved is that a market-on-open fill in a multi-hundred-billion-dollar ETF costs 5 bps all-in including spread and slippage; at 20 bps per side the strategy is being asked to overcome 40 bps per round trip.
- Risk: long only, no leverage, no shorting, no options. 1% of equity risked per trade to an ATR stop, **max 25% of equity per position, max 5 open positions**, cash otherwise. A signal computed on a closed bar is filled at the **next session's open**.

## Data provenance

Source: **Yahoo Finance public chart endpoint**, which needs no key and no account.

```
https://query1.finance.yahoo.com/v8/finance/chart/{TICKER}
    ?period1={unix_start}&period2={unix_end}&interval=1d
    &events=div%2Csplit&includeAdjustedClose=true
```

Pulled 2026-12-06 by `research/fetch_equity.py`, one request per ticker, cached to `research/results/cache_eq/{TICKER}_1d.csv` with full provenance in `equity_data_provenance.json`.

**Why not Stooq.** The brief named Stooq's daily CSV. As of this pull, `stooq.com/q/d/l/?s=spy.us&i=d` no longer returns a CSV to a script: it answers with a JavaScript page that must solve a SHA-256 proof-of-work and POST to `/__verify` before the file is served. Solving that from a script is circumventing a bot check, so it was not done. Yahoo's endpoint is free, keyless, and gives a longer dividend-adjusted series.

**Adjustment.** Yahoo returns a dividend- and split-adjusted close but raw open/high/low. The fetcher computes `factor = adjclose / close` and multiplies open/high/low by the same factor, so the whole OHLC panel is on one total-return basis and the fill price used for entries and exits is adjusted consistently with the close. Raw closes are kept in a `raw_close` column for audit. Returns are therefore **total return**: dividends are in, which matters because it removes roughly 1.9% a year of free return for SPY that a price-only series would have hidden.

**Verification performed before any backtest:**

- SPY 1993-01-29 → 2026-11-30 total-return CAGR **10.63%**, max drawdown **-55.2%** (2008-09). Both match the known history of the S&P 500 total return index, so the adjustment is not inflating or deflating returns.
- QQQ drawdown **-83.0%** into 2002, XLF **-82.7%** in 2008-09: the crashes are in the data, not smoothed away.
- **Zero** daily moves above ±35% in either the raw or the adjusted series for all 13 tickers, i.e. no unhandled split. Yahoo does report one 'split' event on XLK, XLY, XLU, XLB, XLE (2025-12-05) and on XLF (2016-09-19); none of them corresponds to a price discontinuity in the raw series, and the adjusted series shows no jump through them.
- No duplicate dates, no NaNs inside any series, and open/close ratios consistent (median 0.9995).
- Panel has 6,667 sessions over a span whose business-day count is larger only by market holidays — no missing sessions.

## Verdict

**FAIL — nothing cleared the gate.**

The in-sample winner `eq_xs_12-1_k5_r21_reg_vol` gave **8.15% a year at Sharpe 0.77** in-sample (2000-05-26–2016-12-31). On the holdout it gave **6.02% at Sharpe 0.50**, and the walk-forward — the number that matters — gave **6.32% a year at Sharpe 0.54** over 23.5 years.

Why it fails: holdout Sharpe 0.50 < deflated bar 1.00.

Everything else passed. The walk-forward was positive, its Sharpe 0.54 cleared the 0.50 requirement, it made 1073 trades and 18 of 23 walk-forward years were profitable (78.3%). What it could not do is reach the Sharpe a search across 144 configurations demands. Note also that buying and holding SPY over the same walk-forward window made 11.06% a year at Sharpe 0.66, so this lane is not additive to the simplest possible alternative — it is a lower-drawdown way of holding the market.

## Income view

Per-month figures are on a small account, after costs at 5 bps per side. R/mo assumes R10,000 and is shown because that is the size of account this is for.

| Lane | Window | CAGR | Sharpe | Max DD | Trades/yr | % of days in market | Months + | Worst losing streak | Avg month | $/mo on $1,000 | R/mo on R10,000 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `eq_xs_12-1_k5_r21_reg_vol` | In-sample winner | 8.15% | 0.77 | -16.98% | 16.8 | 88.9% | 48.7% | 5 mo | +0.69% | +6.87 | +68.67 |
| `eq_xs_12-1_k5_r21_reg_vol` | …on the holdout | 6.02% | 0.50 | -28.05% | 23.8 | 89.0% | 58.5% | 5 mo | +0.55% | +5.52 | +55.17 |
| SPY buy & hold | same walk-forward window | 11.06% | 0.66 | -55.19% | 0.0 | 100.0% | 66.7% | 5 mo | +0.96% | +9.65 | +96.52 |
| `eq_xs_12-1_k5_r21_reg_vol` (walk-forward) | 2003-05-27 → 2026-11-30 | 6.32% | 0.54 | -29.51% | 45.6 | — | — | 6 mo | — | — | — |
| SPY buy & hold | SPY buy & hold (IS) | 4.92% | 0.34 | -55.19% | 0.0 | 100.0% | 60.3% | 5 mo | +0.49% | +4.94 | +49.40 |
| SPY buy & hold | SPY buy & hold (holdout) | 14.39% | 0.83 | -33.72% | 0.0 | 100.0% | 68.6% | 3 mo | +1.24% | +12.35 | +123.46 |
| `eq_ts_sma50gtsma200_x8.0` (best trend) | holdout | 2.61% | 0.52 | -11.66% | 8.5 | 88.2% | 61.0% | 3 mo | +0.23% | +2.28 | +22.77 |
| `eq_xs_12-1_k5_r21_reg_vol` (best cross-sectional) | holdout | 6.02% | 0.50 | -28.05% | 23.8 | 89.0% | 58.5% | 5 mo | +0.55% | +5.52 | +55.17 |

## In-sample vs holdout vs walk-forward

One row per family (chosen on in-sample Sharpe only) plus the overall winner. The walk-forward column is the honest one: it re-picks the configuration every three years using only the preceding three years.

| Config | Family | IS CAGR | IS Sharpe | Holdout CAGR | Holdout Sharpe | Holdout DD | Holdout trades/yr | Holdout % days in market | Walk-forward CAGR | Walk-forward Sharpe |
|---|---|---|---|---|---|---|---|---|---|---|
| `eq_xs_12-1_k5_r21_reg_vol` | equity_xs | 8.15% | 0.77 | 6.02% | 0.50 | -28.05% | 23.8 | 89.0% | 6.32% | 0.54 |
| `eq_ts_sma50gtsma200_x8.0` | equity_ts | 1.75% | 0.42 | 2.61% | 0.52 | -11.66% | 8.5 | 88.2% | — | — |

## Walk-forward, fold by fold

Each fold picks the best in-sample-Sharpe configuration on its own three-year fit window, then trades the next three years with those settings. No fold sees its own trading window when it chooses.

| Fold | Fit window | Config chosen | Fit Sharpe | CAGR | Sharpe | Max DD | Trades | % days in market | Years + |
|---|---|---|---|---|---|---|---|---|---|
| 2003-05..2006-05 | 2000-05..2003-05 | `eq_xs_6m_k3_r21_reg` | 0.70 | 10.00% | 0.90 | -8.28% | 69 | 97.2% | 3/3 |
| 2006-05..2009-05 | 2003-05..2006-05 | `eq_xs_12-1_k2_r5` | 1.27 | -4.82% | -0.31 | -27.31% | 137 | 100.0% | 1/3 |
| 2009-05..2012-05 | 2006-05..2009-05 | `eq_xs_1m_k5_r21_reg` | 0.80 | 7.16% | 0.62 | -18.81% | 109 | 82.2% | 2/3 |
| 2012-05..2015-05 | 2009-05..2012-05 | `eq_xs_1m_k2_r21_reg` | 0.94 | 6.98% | 1.10 | -3.99% | 69 | 100.0% | 2/3 |
| 2015-05..2018-05 | 2012-05..2015-05 | `eq_xs_12m_k5_r5` | 1.59 | 7.66% | 0.63 | -12.50% | 162 | 100.0% | 3/3 |
| 2018-05..2021-05 | 2015-05..2018-05 | `eq_xs_6m_k5_r5` | 0.95 | 20.14% | 0.96 | -29.51% | 214 | 100.0% | 3/3 |
| 2021-05..2024-05 | 2018-05..2021-05 | `eq_xs_6m_k5_r5_reg` | 1.06 | 1.24% | 0.17 | -19.35% | 175 | 100.0% | 2/3 |
| 2024-05..2026-11 | 2021-05..2024-05 | `eq_xs_12m_k2_r5` | 1.00 | 3.57% | 0.43 | -8.42% | 138 | 100.0% | 2/2 |

Stitched walk-forward: **6.32% a year, Sharpe 0.54, max drawdown -29.51%, 1073 trades (45.6 a year), 18/23 profitable years (78.3%), worst losing streak 6 months** over 23.5 years.

## Cost stress (bps per side)

Every configuration was run at all three levels. A lane that only works at the cheapest assumption does not work.

| Config | 5 bps CAGR | 10 bps CAGR | 20 bps CAGR | 5 bps Sharpe | 10 bps Sharpe | 20 bps Sharpe | Survives 20 bps/side? |
|---|---|---|---|---|---|---|---|
| `eq_xs_12-1_k5_r21_reg_vol` | 6.02% | 5.79% | 5.34% | 0.50 | 0.48 | 0.45 | yes |
| `eq_xs_1m_k5_r21_reg` | 4.68% | 4.12% | 3.00% | 0.41 | 0.37 | 0.29 | yes |
| `eq_xs_12-1_k5_r21_reg` | 6.39% | 6.16% | 5.72% | 0.52 | 0.50 | 0.47 | yes |
| `eq_xs_1m_k3_r21_reg` | 4.44% | 3.89% | 2.81% | 0.43 | 0.39 | 0.30 | yes |
| `eq_xs_1m_k3_r21_reg_vol` | 4.32% | 3.78% | 2.72% | 0.43 | 0.39 | 0.29 | yes |

Walk-forward at the stressed levels: **5.84%** a year at 10 bps per side, **4.89%** at 20 bps per side (Sharpe 0.50 and 0.43).

## Every configuration at 5 bps per side, ranked by in-sample Sharpe

Two notes on the trend family before reading its rows. First, at the declared 1%-risk sizing a position sized off a wide ATR stop is only about 12% of equity, so the four-ETF trend portfolio runs roughly half in cash: the `% days in market` column counts days holding anything, not capital deployed, and its absolute returns are therefore not comparable with the fully invested cross-sectional rows. Second, tight stops bleed: the 2.5-ATR versions churn 60-70 times a year and lose money at every cost level, while the 8-ATR versions hold far longer and break even to slightly positive. That is a cost structure finding, not a market timing finding.

`eq_xs_*` is cross-sectional momentum (1m/3m/6m/12m/12-1 lookback, k names, weekly r5 or monthly r21 rebalance, `_reg` = SPY 200-day filter, `_vol` = 20% vol target). `eq_ts_*` is time-series trend on SPY/QQQ/DIA/IWM as one portfolio with an ATR stop.

| # | Config | Family | IS CAGR | IS Sharpe | Holdout CAGR | Holdout Sharpe | Holdout DD | Trades/yr | % days in market | Months + |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `eq_xs_12-1_k5_r21_reg_vol` | xs | 8.15% | 0.77 | 6.02% | 0.50 | -28.05% | 23.8 | 89.0% | 58.5% |
| 2 | `eq_xs_1m_k5_r21_reg` | xs | 7.11% | 0.76 | 4.68% | 0.41 | -29.73% | 37.7 | 92.4% | 54.2% |
| 3 | `eq_xs_12-1_k5_r21_reg` | xs | 8.14% | 0.76 | 6.39% | 0.52 | -29.35% | 23.4 | 89.0% | 58.5% |
| 4 | `eq_xs_1m_k3_r21_reg` | xs | 6.02% | 0.75 | 4.44% | 0.43 | -25.20% | 27.3 | 99.2% | 52.5% |
| 5 | `eq_xs_1m_k3_r21_reg_vol` | xs | 6.00% | 0.75 | 4.32% | 0.43 | -25.20% | 27.0 | 99.2% | 53.4% |
| 6 | `eq_xs_1m_k5_r21_reg_vol` | xs | 6.95% | 0.75 | 4.43% | 0.40 | -29.73% | 36.3 | 98.3% | 54.2% |
| 7 | `eq_xs_12m_k5_r21_reg_vol` | xs | 7.92% | 0.74 | 7.10% | 0.57 | -25.96% | 24.8 | 89.0% | 55.1% |
| 8 | `eq_xs_12m_k5_r21_reg` | xs | 7.94% | 0.73 | 7.69% | 0.61 | -27.29% | 25.0 | 95.8% | 56.8% |
| 9 | `eq_xs_12-1_k3_r21_reg` | xs | 6.71% | 0.73 | 5.26% | 0.49 | -22.67% | 18.0 | 91.6% | 64.4% |
| 10 | `eq_xs_12-1_k3_r21_reg_vol` | xs | 6.70% | 0.73 | 5.03% | 0.48 | -21.85% | 17.9 | 98.3% | 64.4% |
| 11 | `eq_xs_3m_k2_r21_reg` | xs | 4.33% | 0.70 | 3.21% | 0.41 | -18.23% | 16.7 | 84.8% | 53.4% |
| 12 | `eq_xs_3m_k2_r21_reg_vol` | xs | 4.28% | 0.70 | 3.08% | 0.40 | -18.23% | 16.5 | 85.7% | 53.4% |
| 13 | `eq_xs_12-1_k2_r21_reg` | xs | 4.50% | 0.68 | 5.35% | 0.65 | -13.71% | 13.6 | 84.8% | 55.1% |
| 14 | `eq_xs_12-1_k2_r21_reg_vol` | xs | 4.50% | 0.68 | 5.33% | 0.65 | -13.63% | 13.5 | 94.9% | 55.1% |
| 15 | `eq_xs_6m_k5_r21_reg` | xs | 6.86% | 0.67 | 5.24% | 0.42 | -32.79% | 26.0 | 100.0% | 55.9% |
| 16 | `eq_xs_6m_k5_r21_reg_vol` | xs | 6.56% | 0.66 | 4.71% | 0.39 | -32.79% | 25.5 | 97.5% | 55.9% |
| 17 | `eq_xs_3m_k3_r21_reg` | xs | 5.54% | 0.65 | 5.30% | 0.49 | -24.69% | 22.6 | 88.2% | 53.4% |
| 18 | `eq_xs_3m_k5_r21_reg` | xs | 6.44% | 0.65 | 7.99% | 0.62 | -30.09% | 30.0 | 96.6% | 55.1% |
| 19 | `eq_xs_3m_k3_r21_reg_vol` | xs | 5.39% | 0.64 | 4.77% | 0.46 | -24.69% | 21.6 | 94.1% | 52.5% |
| 20 | `eq_xs_6m_k2_r21_reg` | xs | 4.06% | 0.64 | 1.74% | 0.24 | -15.86% | 15.4 | 87.4% | 52.5% |
| 21 | `eq_xs_6m_k2_r21_reg_vol` | xs | 4.06% | 0.64 | 1.60% | 0.23 | -15.86% | 15.2 | 87.4% | 52.5% |
| 22 | `eq_xs_6m_k3_r21_reg` | xs | 5.60% | 0.64 | 3.51% | 0.34 | -24.01% | 21.2 | 84.8% | 52.5% |
| 23 | `eq_xs_6m_k3_r21_reg_vol` | xs | 5.56% | 0.64 | 3.22% | 0.32 | -24.01% | 20.8 | 89.0% | 52.5% |
| 24 | `eq_xs_12m_k3_r21_reg` | xs | 5.82% | 0.64 | 6.93% | 0.64 | -19.14% | 19.1 | 89.0% | 60.2% |
| 25 | `eq_xs_12m_k3_r21_reg_vol` | xs | 5.82% | 0.64 | 6.79% | 0.63 | -18.29% | 18.9 | 89.0% | 60.2% |
| 26 | `eq_xs_3m_k5_r21_reg_vol` | xs | 6.04% | 0.62 | 7.12% | 0.57 | -30.09% | 29.1 | 89.9% | 54.2% |
| 27 | `eq_xs_12m_k2_r21_reg` | xs | 4.07% | 0.62 | 4.66% | 0.58 | -13.71% | 14.1 | 85.7% | 55.1% |
| 28 | `eq_xs_12m_k2_r21_reg_vol` | xs | 4.07% | 0.62 | 4.64% | 0.58 | -13.63% | 14.0 | 84.0% | 55.1% |
| 29 | `eq_xs_1m_k2_r21_reg` | xs | 3.63% | 0.61 | 3.35% | 0.42 | -16.78% | 19.3 | 100.0% | 51.7% |
| 30 | `eq_xs_1m_k2_r21_reg_vol` | xs | 3.63% | 0.61 | 3.46% | 0.44 | -16.78% | 19.3 | 100.0% | 51.7% |
| 31 | `eq_xs_12-1_k5_r5_reg_vol` | xs | 5.67% | 0.56 | 8.30% | 0.69 | -17.65% | 60.4 | 94.5% | 61.0% |
| 32 | `eq_xs_12m_k5_r5_reg_vol` | xs | 5.37% | 0.53 | 7.17% | 0.60 | -21.76% | 64.1 | 85.5% | 59.3% |
| 33 | `eq_xs_12-1_k5_r5_reg` | xs | 5.40% | 0.53 | 8.75% | 0.72 | -18.04% | 57.6 | 96.3% | 61.0% |
| 34 | `eq_xs_3m_k2_r5_reg_vol` | xs | 3.13% | 0.52 | 3.41% | 0.46 | -11.02% | 50.3 | 88.9% | 53.4% |
| 35 | `eq_xs_3m_k2_r5_reg` | xs | 3.08% | 0.51 | 3.41% | 0.46 | -11.02% | 50.5 | 86.7% | 53.4% |
| 36 | `eq_xs_12m_k5_r5_reg` | xs | 5.20% | 0.51 | 7.52% | 0.61 | -23.22% | 62.2 | 85.9% | 59.3% |
| 37 | `eq_xs_12m_k5_r21_vol` | xs | 6.58% | 0.50 | 11.02% | 0.73 | -30.78% | 28.5 | 100.0% | 65.3% |
| 38 | `eq_xs_12-1_k5_r5_vol` | xs | 6.66% | 0.50 | 12.46% | 0.82 | -24.39% | 72.2 | 100.0% | 69.5% |
| 39 | `eq_xs_12-1_k5_r21_vol` | xs | 6.56% | 0.49 | 9.32% | 0.63 | -32.49% | 27.6 | 100.0% | 66.9% |
| 40 | `eq_xs_3m_k3_r5_reg_vol` | xs | 3.93% | 0.48 | 5.45% | 0.56 | -18.19% | 63.3 | 91.0% | 57.6% |
| 41 | `eq_xs_12m_k5_r21` | xs | 6.62% | 0.48 | 12.80% | 0.79 | -33.31% | 28.1 | 100.0% | 65.3% |
| 42 | `eq_xs_3m_k3_r5_reg` | xs | 3.88% | 0.47 | 5.75% | 0.57 | -18.46% | 64.3 | 93.4% | 57.6% |
| 43 | `eq_xs_12-1_k5_r5` | xs | 6.79% | 0.47 | 14.56% | 0.86 | -30.97% | 65.4 | 100.0% | 69.5% |
| 44 | `eq_xs_6m_k5_r5_reg` | xs | 4.51% | 0.46 | 7.48% | 0.63 | -19.35% | 64.9 | 99.4% | 66.1% |
| 45 | `eq_xs_6m_k5_r5_reg_vol` | xs | 4.46% | 0.46 | 7.02% | 0.61 | -19.26% | 65.0 | 99.6% | 62.7% |
| 46 | `eq_xs_6m_k5_r21_vol` | xs | 5.90% | 0.46 | 8.91% | 0.63 | -30.64% | 30.6 | 100.0% | 64.4% |
| 47 | `eq_xs_12m_k5_r5_vol` | xs | 6.04% | 0.46 | 10.55% | 0.72 | -25.91% | 77.6 | 100.0% | 66.1% |
| 48 | `eq_xs_12-1_k3_r5_reg` | xs | 3.84% | 0.46 | 7.12% | 0.68 | -15.59% | 46.5 | 96.2% | 61.9% |
| 49 | `eq_xs_12-1_k3_r5_reg_vol` | xs | 3.90% | 0.46 | 6.98% | 0.67 | -15.59% | 46.1 | 94.1% | 61.9% |
| 50 | `eq_xs_12-1_k3_r21_vol` | xs | 5.33% | 0.46 | 8.48% | 0.65 | -26.49% | 20.7 | 100.0% | 68.6% |
| 51 | `eq_xs_12m_k2_r5_reg` | xs | 2.77% | 0.45 | 5.51% | 0.69 | -12.39% | 40.4 | 85.9% | 59.3% |
| 52 | `eq_xs_12m_k2_r5_reg_vol` | xs | 2.77% | 0.45 | 5.49% | 0.69 | -12.39% | 40.0 | 86.6% | 59.3% |
| 53 | `eq_xs_12-1_k2_r5_reg` | xs | 2.76% | 0.45 | 5.28% | 0.67 | -12.53% | 37.8 | 88.8% | 55.9% |
| 54 | `eq_xs_12-1_k2_r5_reg_vol` | xs | 2.76% | 0.45 | 5.20% | 0.66 | -12.53% | 37.4 | 88.8% | 55.9% |
| 55 | `eq_xs_12m_k3_r5_reg` | xs | 3.67% | 0.44 | 6.94% | 0.65 | -17.57% | 50.5 | 94.8% | 60.2% |
| 56 | `eq_xs_12m_k3_r5_reg_vol` | xs | 3.69% | 0.44 | 6.88% | 0.65 | -17.18% | 50.1 | 93.8% | 60.2% |
| 57 | `eq_xs_3m_k5_r21_vol` | xs | 5.15% | 0.43 | 6.22% | 0.48 | -28.00% | 36.1 | 100.0% | 63.6% |
| 58 | `eq_xs_6m_k5_r5_vol` | xs | 5.35% | 0.43 | 11.18% | 0.77 | -23.62% | 80.5 | 100.0% | 67.8% |
| 59 | `eq_xs_12m_k5_r5` | xs | 6.03% | 0.43 | 12.60% | 0.78 | -31.34% | 70.4 | 100.0% | 66.1% |
| 60 | `eq_xs_12-1_k3_r21` | xs | 5.13% | 0.43 | 9.52% | 0.69 | -27.38% | 20.6 | 100.0% | 68.6% |
| 61 | `eq_xs_12-1_k5_r21` | xs | 6.01% | 0.43 | 10.88% | 0.67 | -35.87% | 26.3 | 100.0% | 66.9% |
| 62 | `eq_xs_6m_k3_r5_reg` | xs | 3.48% | 0.42 | 5.47% | 0.54 | -15.03% | 57.0 | 92.4% | 59.3% |
| 63 | `eq_xs_6m_k3_r5_reg_vol` | xs | 3.53% | 0.42 | 5.23% | 0.52 | -15.03% | 56.3 | 94.6% | 59.3% |
| 64 | `eq_xs_6m_k5_r21` | xs | 5.61% | 0.42 | 10.39% | 0.68 | -32.90% | 30.3 | 100.0% | 64.4% |
| 65 | `eq_xs_12-1_k3_r5` | xs | 4.95% | 0.42 | 11.21% | 0.80 | -24.53% | 53.8 | 100.0% | 68.6% |
| 66 | `eq_ts_sma50gtsma200_x8.0` | ts | 1.75% | 0.42 | 2.61% | 0.52 | -11.66% | 8.5 | 88.2% | 61.0% |
| 67 | `eq_xs_3m_k5_r5_vol` | xs | 5.00% | 0.41 | 9.03% | 0.66 | -24.30% | 92.4 | 100.0% | 64.4% |
| 68 | `eq_xs_12-1_k2_r21` | xs | 3.55% | 0.41 | 8.40% | 0.82 | -15.29% | 15.7 | 100.0% | 63.6% |
| 69 | `eq_xs_12-1_k2_r21_vol` | xs | 3.54% | 0.41 | 7.99% | 0.79 | -15.29% | 15.4 | 100.0% | 63.6% |
| 70 | `eq_xs_12-1_k3_r5_vol` | xs | 4.70% | 0.41 | 10.17% | 0.78 | -21.05% | 54.6 | 100.0% | 68.6% |
| 71 | `eq_xs_12m_k2_r5` | xs | 3.36% | 0.40 | 7.79% | 0.78 | -17.50% | 46.8 | 100.0% | 68.6% |
| 72 | `eq_xs_12m_k2_r5_vol` | xs | 3.34% | 0.40 | 7.35% | 0.76 | -16.88% | 46.5 | 100.0% | 68.6% |
| 73 | `eq_xs_12m_k3_r5_vol` | xs | 4.38% | 0.40 | 10.11% | 0.79 | -19.80% | 58.6 | 100.0% | 68.6% |
| 74 | `eq_xs_3m_k3_r21_vol` | xs | 4.23% | 0.39 | 5.32% | 0.46 | -23.10% | 26.1 | 100.0% | 65.3% |
| 75 | `eq_xs_3m_k5_r5` | xs | 5.23% | 0.39 | 10.92% | 0.71 | -30.13% | 85.7 | 100.0% | 65.3% |
| 76 | `eq_xs_12m_k3_r21_vol` | xs | 4.35% | 0.39 | 9.91% | 0.76 | -20.96% | 21.9 | 100.0% | 70.3% |
| 77 | `eq_xs_3m_k2_r21_vol` | xs | 3.17% | 0.38 | 4.55% | 0.49 | -18.58% | 19.7 | 100.0% | 61.9% |
| 78 | `eq_xs_6m_k5_r5` | xs | 5.03% | 0.38 | 13.12% | 0.82 | -29.53% | 74.7 | 100.0% | 67.8% |
| 79 | `eq_xs_12m_k3_r5` | xs | 4.29% | 0.38 | 11.16% | 0.82 | -21.67% | 58.3 | 100.0% | 68.6% |
| 80 | `eq_xs_6m_k2_r5_reg` | xs | 2.21% | 0.37 | 4.45% | 0.59 | -9.90% | 44.6 | 88.9% | 56.8% |
| 81 | `eq_xs_6m_k2_r5_reg_vol` | xs | 2.21% | 0.37 | 4.34% | 0.58 | -9.90% | 44.2 | 88.9% | 56.8% |
| 82 | `eq_xs_12m_k2_r21` | xs | 3.10% | 0.37 | 7.93% | 0.79 | -15.29% | 16.4 | 100.0% | 65.3% |
| 83 | `eq_xs_12m_k2_r21_vol` | xs | 3.09% | 0.37 | 7.52% | 0.76 | -15.29% | 16.1 | 100.0% | 65.3% |
| 84 | `eq_xs_12m_k3_r21` | xs | 4.18% | 0.37 | 10.64% | 0.78 | -21.58% | 22.1 | 100.0% | 70.3% |
| 85 | `eq_xs_12-1_k2_r5` | xs | 3.12% | 0.37 | 8.46% | 0.82 | -15.61% | 44.6 | 100.0% | 63.6% |
| 86 | `eq_xs_3m_k2_r21` | xs | 3.06% | 0.36 | 4.55% | 0.49 | -18.58% | 19.9 | 100.0% | 61.9% |
| 87 | `eq_xs_12-1_k2_r5_vol` | xs | 3.08% | 0.36 | 7.90% | 0.79 | -15.23% | 44.5 | 100.0% | 63.6% |
| 88 | `eq_xs_1m_k5_r5_vol` | xs | 3.99% | 0.35 | 8.72% | 0.67 | -26.05% | 118.3 | 100.0% | 66.1% |
| 89 | `eq_xs_3m_k5_r5_reg_vol` | xs | 3.13% | 0.35 | 6.66% | 0.60 | -18.68% | 75.5 | 92.2% | 59.3% |
| 90 | `eq_xs_3m_k5_r21` | xs | 4.47% | 0.35 | 7.70% | 0.55 | -30.50% | 36.1 | 100.0% | 62.7% |
| 91 | `eq_xs_6m_k3_r21_vol` | xs | 3.77% | 0.35 | 6.39% | 0.52 | -22.87% | 24.7 | 100.0% | 61.9% |
| 92 | `eq_xs_1m_k5_r5` | xs | 4.44% | 0.34 | 10.77% | 0.73 | -31.22% | 113.0 | 100.0% | 66.9% |
| 93 | `eq_xs_1m_k5_r5_reg_vol` | xs | 2.91% | 0.34 | 7.15% | 0.68 | -16.52% | 97.4 | 92.2% | 57.6% |
| 94 | `eq_xs_1m_k5_r5_reg` | xs | 2.82% | 0.33 | 7.34% | 0.67 | -16.66% | 97.6 | 86.6% | 57.6% |
| 95 | `eq_xs_1m_k5_r21_vol` | xs | 3.64% | 0.33 | 5.98% | 0.50 | -24.59% | 48.4 | 100.0% | 61.9% |
| 96 | `eq_xs_3m_k3_r5_vol` | xs | 3.38% | 0.33 | 4.55% | 0.41 | -20.49% | 74.5 | 100.0% | 58.5% |
| 97 | `eq_xs_6m_k3_r5_vol` | xs | 3.47% | 0.33 | 6.44% | 0.54 | -22.40% | 68.2 | 100.0% | 63.6% |
| 98 | `eq_ts_pxgtsma210_x8.0` | ts | 1.16% | 0.33 | 2.50% | 0.59 | -7.94% | 17.2 | 89.6% | 63.6% |
| 99 | `eq_xs_1m_k5_r21` | xs | 3.75% | 0.32 | 6.97% | 0.53 | -27.34% | 48.2 | 100.0% | 61.9% |
| 100 | `eq_xs_3m_k3_r21` | xs | 3.57% | 0.32 | 5.82% | 0.48 | -24.03% | 26.6 | 100.0% | 65.3% |
| 101 | `eq_xs_6m_k2_r5` | xs | 2.55% | 0.32 | 5.92% | 0.62 | -17.49% | 54.0 | 100.0% | 61.9% |
| 102 | `eq_xs_6m_k2_r5_vol` | xs | 2.54% | 0.32 | 5.43% | 0.59 | -17.06% | 53.8 | 100.0% | 61.9% |
| 103 | `eq_xs_1m_k3_r5_reg` | xs | 2.25% | 0.31 | 7.44% | 0.76 | -14.08% | 79.2 | 91.6% | 60.2% |
| 104 | `eq_xs_1m_k3_r5_reg_vol` | xs | 2.23% | 0.31 | 7.36% | 0.78 | -12.66% | 78.8 | 91.1% | 59.3% |
| 105 | `eq_xs_6m_k2_r21` | xs | 2.55% | 0.31 | 6.02% | 0.62 | -15.29% | 18.3 | 100.0% | 63.6% |
| 106 | `eq_xs_6m_k2_r21_vol` | xs | 2.56% | 0.31 | 5.71% | 0.60 | -15.29% | 18.0 | 100.0% | 63.6% |
| 107 | `eq_xs_3m_k5_r5_reg` | xs | 2.72% | 0.30 | 7.16% | 0.62 | -20.29% | 74.9 | 91.2% | 59.3% |
| 108 | `eq_xs_6m_k3_r5` | xs | 3.21% | 0.30 | 7.49% | 0.59 | -25.23% | 68.0 | 100.0% | 63.6% |
| 109 | `eq_xs_6m_k3_r21` | xs | 3.25% | 0.30 | 7.39% | 0.58 | -23.71% | 24.8 | 100.0% | 61.9% |
| 110 | `eq_ts_pxgtsma200_x8.0` | ts | 1.07% | 0.30 | 2.55% | 0.60 | -7.19% | 17.7 | 89.4% | 64.4% |
| 111 | `eq_xs_3m_k3_r5` | xs | 3.11% | 0.29 | 5.17% | 0.43 | -23.51% | 75.0 | 100.0% | 58.5% |
| 112 | `eq_xs_1m_k2_r5_reg` | xs | 1.50% | 0.28 | 5.49% | 0.75 | -11.00% | 59.6 | 97.1% | 57.6% |
| 113 | `eq_xs_1m_k2_r5_reg_vol` | xs | 1.47% | 0.28 | 5.56% | 0.77 | -10.40% | 59.6 | 89.1% | 56.8% |
| 114 | `eq_xs_3m_k2_r5_vol` | xs | 2.12% | 0.27 | 3.33% | 0.39 | -17.42% | 55.8 | 100.0% | 58.5% |
| 115 | `eq_ts_ema20gtema100_x8.0` | ts | 0.98% | 0.26 | 2.43% | 0.55 | -8.37% | 10.1 | 87.2% | 59.3% |
| 116 | `eq_xs_3m_k2_r5` | xs | 1.90% | 0.24 | 3.40% | 0.39 | -17.84% | 55.5 | 100.0% | 58.5% |
| 117 | `eq_xs_1m_k2_r21` | xs | 1.42% | 0.19 | 3.40% | 0.40 | -16.70% | 23.9 | 100.0% | 57.6% |
| 118 | `eq_xs_1m_k3_r5_vol` | xs | 1.57% | 0.19 | 8.62% | 0.73 | -22.53% | 92.5 | 100.0% | 62.7% |
| 119 | `eq_xs_1m_k2_r21_vol` | xs | 1.30% | 0.18 | 3.22% | 0.39 | -16.70% | 23.8 | 100.0% | 57.6% |
| 120 | `eq_xs_1m_k3_r5` | xs | 1.57% | 0.18 | 9.43% | 0.75 | -25.40% | 92.7 | 100.0% | 62.7% |
| 121 | `eq_xs_1m_k3_r21_vol` | xs | 1.26% | 0.16 | 5.22% | 0.47 | -28.58% | 32.8 | 100.0% | 58.5% |
| 122 | `eq_ts_sma50gtsma200_x4.0` | ts | 0.80% | 0.13 | 1.45% | 0.19 | -25.69% | 26.1 | 88.2% | 56.8% |
| 123 | `eq_xs_1m_k3_r21` | xs | 0.59% | 0.11 | 5.76% | 0.50 | -28.58% | 32.9 | 100.0% | 58.5% |
| 124 | `eq_xs_1m_k2_r5_vol` | xs | 0.54% | 0.10 | 5.47% | 0.63 | -15.66% | 68.9 | 100.0% | 63.6% |
| 125 | `eq_xs_1m_k2_r5` | xs | 0.34% | 0.08 | 5.61% | 0.62 | -15.81% | 69.2 | 100.0% | 63.6% |
| 126 | `eq_ts_pxgtsma210_x4.0` | ts | -0.06% | 0.03 | 1.75% | 0.23 | -22.61% | 32.8 | 89.6% | 58.5% |
| 127 | `eq_ts_pxgtsma200_x4.0` | ts | -0.23% | 0.01 | 1.73% | 0.23 | -22.03% | 33.3 | 89.4% | 59.3% |
| 128 | `eq_ts_ema20gtema100_x4.0` | ts | -1.01% | -0.08 | 1.49% | 0.20 | -20.33% | 27.6 | 87.2% | 56.8% |
| 129 | `eq_ts_sma50gtsma200_x4.0_xh` | ts | -0.50% | -0.23 | -0.75% | -0.25 | -11.55% | 64.3 | 29.6% | 31.4% |
| 130 | `eq_ts_sma50gtsma200_x2.5` | ts | -3.54% | -0.25 | -4.64% | -0.26 | -49.49% | 60.5 | 88.0% | 45.8% |
| 131 | `eq_ts_sma50gtsma200_x8.0_xh` | ts | -0.32% | -0.27 | -0.02% | -0.01 | -4.42% | 64.0 | 29.6% | 32.2% |
| 132 | `eq_ts_pxgtsma210_x2.5` | ts | -4.08% | -0.32 | -3.43% | -0.20 | -41.17% | 64.9 | 89.4% | 50.0% |
| 133 | `eq_ts_sma50gtsma200_x2.5_xh` | ts | -0.87% | -0.32 | -1.64% | -0.47 | -17.39% | 64.7 | 29.5% | 30.5% |
| 134 | `eq_ts_pxgtsma200_x2.5` | ts | -4.24% | -0.34 | -3.41% | -0.20 | -40.87% | 65.0 | 89.2% | 50.8% |
| 135 | `eq_ts_pxgtsma210_x4.0_xh` | ts | -0.80% | -0.35 | -0.95% | -0.31 | -12.69% | 69.8 | 31.2% | 33.1% |
| 136 | `eq_ts_pxgtsma200_x4.0_xh` | ts | -0.83% | -0.36 | -0.94% | -0.31 | -12.63% | 69.9 | 31.2% | 33.1% |
| 137 | `eq_ts_pxgtsma210_x8.0_xh` | ts | -0.48% | -0.38 | -0.13% | -0.08 | -5.03% | 69.5 | 31.2% | 33.1% |
| 138 | `eq_ts_pxgtsma200_x8.0_xh` | ts | -0.49% | -0.39 | -0.13% | -0.08 | -5.00% | 69.6 | 31.2% | 33.1% |
| 139 | `eq_ts_ema20gtema100_x4.0_xh` | ts | -0.94% | -0.41 | -0.93% | -0.31 | -12.46% | 69.9 | 31.1% | 33.1% |
| 140 | `eq_ts_ema20gtema100_x8.0_xh` | ts | -0.54% | -0.43 | -0.13% | -0.07 | -4.90% | 69.6 | 31.2% | 33.1% |
| 141 | `eq_ts_pxgtsma210_x2.5_xh` | ts | -1.31% | -0.45 | -1.89% | -0.52 | -19.48% | 70.2 | 31.1% | 31.4% |
| 142 | `eq_ts_ema20gtema100_x2.5` | ts | -5.89% | -0.46 | -4.29% | -0.27 | -45.13% | 60.2 | 87.1% | 46.6% |
| 143 | `eq_ts_pxgtsma200_x2.5_xh` | ts | -1.35% | -0.47 | -1.88% | -0.52 | -19.40% | 70.3 | 31.1% | 31.4% |
| 144 | `eq_ts_ema20gtema100_x2.5_xh` | ts | -1.52% | -0.52 | -1.88% | -0.52 | -19.21% | 70.3 | 31.0% | 31.4% |

## Multiple testing

**144 configurations** were run, each at three cost levels (432 backtests, all in `trial_log.csv` with `window=1d_eq`). With a 9.9-year holdout the deflated bar for that many trials is a Sharpe of **1.00** — the number a strategy must beat before its result stops being explainable by having tried this many things. This is the advantage of the equity lane: over 16 months the same correction demanded 2.65, a bar nothing honest could clear; over ten years it is about 1.0, which is a bar a real edge can clear.

| Measure | Value |
|---|---|
| Configurations tried | 144 |
| Holdout length | 9.91 years |
| Observed holdout Sharpe | 0.50 |
| p-value, uncorrected | 0.1155 |
| p-value, Bonferroni | 1.0000 |
| Sharpe needed, Bonferroni | 1.14 |
| **Sharpe needed, deflated for the search** | **1.00** |

## No look-ahead — truncation test

Each probe strategy was run on the full panel and again on the panel truncated at 2015-06-30. If any signal used data from after the bar it was computed on, the two equity curves would diverge before the cut.

| Probe | Bars compared | Max absolute equity difference | Identical |
|---|---|---|---|
| `eq_xs_6m_k3_r21` | 3796 | 0.0000000000 | **yes** |
| `eq_ts_pxgtsma200_x2.5` | 3796 | 0.0000000000 | **yes** |

## Against the crypto lanes

| Lane | Period | CAGR | Sharpe | Months + | At the stress cost |
|---|---|---|---|---|---|
| Crypto weekly rotation (reference) | 2023-01..2026-11 | +7.53% | 0.50 | 39.1% | 5.52% at 100 bps round trip |
| Crypto daily rotation k5/l30 | 2023-01..2026-11 | +16.54% | 0.56 | 39.1% | -0.27%, dies at 100 bps |
| **Equity lane walk-forward** | 2003-05-27..2026-11-30 | 6.32% | 0.54 | — | 4.89% at 20 bps/side |

| SPY buy & hold, same walk-forward | 2003-05-26..2026-11-30 | 11.06% | 0.66 | 66.7% | never traded |
| SPY buy & hold, same holdout | 2017-01..2026-11 | 14.39% | 0.83 | 68.6% | never traded |

The comparison that matters is not the headline CAGR. It is that the crypto lanes were measured on 3.9 years of out-of-sample data that had already been looked at, while the equity walk-forward is 23 years of genuinely forward-stepped decisions. A 0.5 Sharpe measured forward over 23 years is worth more than a 0.56 measured once over 3.9 years that were part of a search.

## On a phone, in plain words

I tested the boring version of your idea on real US market history: 13 big exchange-traded funds, from mid-2000 to the end of last month, about 26 years, with dividends and every crash included. Costs are charged both ways.

It beats buying and holding nothing, but it does not beat buying and holding the index: over the same twenty-three years, simply owning SPY made 11.06% a year against the strategy's 6.32%, though the strategy's worst fall was -29.51% against SPY's -55.19%.

The best version made 8.15% a year on the earlier data, then 6.02% a year on the years it had never seen, and when I re-picked it every three years and only ever let it use the past, it made 6.32% a year with a -29.51% worst fall. That is real but it is not better than simply owning the index, and it does not clear the bar I set.

The important difference from the last two studies: this time I am not guessing from sixteen months. Twenty-three years of stepping forward is a fair test, and the answer it gives is no. That is a much more useful "no" than the last one.

Nothing in the bot was touched: `bot.py`, `config.json`, the workflow, the cron, the concurrency and the secrets are exactly as they were. No order of any kind was placed.

## Reproduce

```
python research/fetch_equity.py     # 13 ETFs, daily, keyless, dividend-adjusted
python research/equity_lane.py      # 144 configs x 3 cost levels + walk-forward
```

Engines are the shared ones in `research/daily_scan.py` (`run_weights`, `run_entries`, `metrics`), which fill at the next session's open and charge costs per side on traded notional. Sharpe is annualised at 252 sessions.
