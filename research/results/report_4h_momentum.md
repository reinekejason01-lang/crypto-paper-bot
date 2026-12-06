# 4h cross-sectional momentum on 12 majors — a pre-declared test

_Generated 2026-12-06T19:01:55+00:00_

- Universe: **12 USD majors** on 4h bars from Coinbase's public candles (free, no key): `ADA/USD`, `AVAX/USD`, `BCH/USD`, `BTC/USD`, `DOGE/USD`, `DOT/USD`, `ETH/USD`, `LINK/USD`, `LTC/USD`, `MATIC/USD`, `SOL/USD`, `XRP/USD`.
- History: 5,844 four-hour bars, 2022-12-01 00:00 → 2026-11-30 18:00. This is the entire 4h sample; there is no earlier 4h history for these pairs.
- In-sample (parameters chosen here only): **2023-07-01 → 2025-06-30**. 2022-12 → 2023-06 is warm-up for every configuration (the 200-day regime filter needs 1,200 bars), so it is excluded from every measurement rather than charged to some rows.
- Holdout (read once per configuration): **2025-07-01 → 2026-11-30** (1.42 years).
- Costs: **50 bps round trip** baseline, every configuration re-run at 50 / 75 / 100 bps.
- Risk: long only, no leverage, equal weight inside the basket, **max 25% of equity per position** (so k=2 deploys 50% of equity, k=5 deploys 100%), fills at the next bar's open. Cross-sectional momentum ranks `close / close[-look] - 1` and holds the top k.

**Gate declared before running:** positive in-sample CAGR, positive holdout CAGR, holdout Sharpe ≥ 0.50, ≥ 30 holdout trades, ≥ 50% of holdout months profitable, and a holdout Sharpe above the deflated-Sharpe threshold for **144 configurations** (2.65).

## The split is honest but weak — read this before the tables

The 4h lead was discovered *by looking at* 2022-12..2026-11. That window is therefore burned: it cannot also be the window that validates it. No untouched 4h history exists — Coinbase 4h candles for these 12 pairs begin 2022-12-01 and that is the whole sample. Splitting it into in-sample and holdout is the best available defence and it is a **feeble** one.

A 16-month holdout is a weak test. A Sharpe of 1.0 over 16 months is not rare under pure luck; clearing the gate below would not be proof of an edge, and failing it is not proof there is none. With 144 configurations tried, the deflated-Sharpe clause alone demands a holdout Sharpe of 2.65 — over 1.42 years that is very close to unreachable by any honest strategy. That is a property of the window, not of the strategy. **The forward paper period is the only real out-of-sample a strategy can ever have.** Nothing here settles the question; forward time does.

## Verdict

**FAIL — nothing cleared the gate.**

The in-sample winner was `4h_mom_l180_k2_r7d_reg_vol` (IS 31.53% a year, Sharpe 2.21). Read once on the holdout it gave 6.50% a year, Sharpe 0.83, max drawdown -9.64%.

Why it fails: 21 holdout trades < 30; 12.5% of holdout months profitable < 50%; holdout Sharpe 0.83 < deflated threshold 2.65.

Across the landscape, **86 of 144** configurations were profitable on the holdout at 50 bps, and **0** cleared every clause.

## Selected configuration, in-sample vs holdout

Chosen on in-sample Sharpe only (and ≥ 20 in-sample trades), then read once. The frequency columns are holdout-only: the share of days on which at least one new position was opened, and the average number of positions held.

| Config | Params | IS CAGR | IS Sharpe | IS trades | Holdout CAGR | Holdout Sharpe | Holdout DD | Holdout trades | **% days with entry** | Avg open positions | Holdout months + | Gate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `4h_mom_l180_k2_r7d_reg_vol` | look 180b, k 2, rebal 7d, regime on, vol on | 31.53% | 2.21 | 67 | 6.50% | 0.83 | -9.64% | 21 | **2.1%** | 0.62 | 12.5% | fail |

## Cost stress — the deflated winner and the rest of the top five

If a strategy only works at the cheapest cost assumption, it does not work. 50 bps round trip is 20 bps fee + 5 bps slippage per side.

| Config | 50 bps CAGR | 75 bps CAGR | 100 bps CAGR | 50 bps Sharpe | 75 bps Sharpe | 100 bps Sharpe | Survives 100 bps? |
|---|---|---|---|---|---|---|---|
| `4h_mom_l180_k2_r7d_reg_vol` | 6.50% | 6.13% | 5.75% | 0.83 | 0.78 | 0.74 | yes |
| `4h_mom_l180_k2_r3d_reg_vol` | 4.30% | 3.65% | 3.01% | 0.54 | 0.47 | 0.40 | yes |
| `4h_mom_l180_k2_r3d_reg` | -1.70% | -2.53% | -3.35% | 0.02 | -0.03 | -0.09 | **no** |
| `4h_mom_l60_k2_r7d_reg_vol` | 8.69% | 8.13% | 7.56% | 1.03 | 0.97 | 0.90 | yes |
| `4h_mom_l180_k2_r7d_reg` | 2.58% | 1.99% | 1.41% | 0.28 | 0.24 | 0.21 | yes |

## Holdout income view (after costs, 50 bps)

What the top five would have paid per month on a small account. R/mo assumes R10,000 (~$550) and is shown only because that is the size of account this is for.

| Config | Avg month | Worst month | Months + | $/mo on $1,000 | R/mo on R10,000 | Trades/yr |
|---|---|---|---|---|---|---|
| `4h_mom_l180_k2_r7d_reg_vol` | +0.64% | -5.02% | 12.5% | +6.43 | +64.33 | 14.8 |
| `4h_mom_l180_k2_r3d_reg_vol` | +0.46% | -6.31% | 12.5% | +4.61 | +46.14 | 31.1 |
| `4h_mom_l180_k2_r3d_reg` | +0.01% | -11.54% | 12.5% | +0.08 | +0.77 | 29.0 |
| `4h_mom_l60_k2_r7d_reg_vol` | +0.82% | -4.63% | 18.8% | +8.22 | +82.24 | 18.4 |
| `4h_mom_l180_k2_r7d_reg` | +0.41% | -10.76% | 12.5% | +4.12 | +41.17 | 16.2 |

## Multiple testing — how many shots were taken

**144 configurations** were run, each at 3 cost levels (432 backtests, all in `trial_log.csv` with `window=4h`). Correcting for that search at the holdout Sharpe of the selected config:

| Measure | Value |
|---|---|
| Configurations tried | 144 |
| Holdout length | 1.42 years |
| Observed holdout Sharpe | 0.83 |
| p-value, uncorrected | 0.3234 |
| p-value, Bonferroni over 144 trials | 1.0000 |
| Sharpe needed, Bonferroni | 3.01 |
| **Sharpe needed, deflated for the search** | **2.65** |

Over 1.42 years, a Sharpe above ~2.6 is what chance alone would need to be beaten before any claim of skill once 144 strategies were tried. A holdout Sharpe of 0.8–1.2 over 16 months is not statistically distinguishable from luck at that trial count.

## Every configuration at 50 bps, ranked by in-sample Sharpe

The full grid: 4 lookbacks × 3 basket sizes × 3 rebalance clocks × regime on/off × vol target on/off. `_reg` is the BTC 200-day switch, `_vol` the 20% vol target.

| # | Config | Look | k | Rebal | Regime | Vol tgt | IS CAGR | IS Sharpe | Holdout CAGR | Holdout Sharpe | Holdout DD | Holdout trades | % days entry | Avg pos | Months + | Gate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `4h_mom_l180_k2_r7d_reg_vol` | 180 | 2 | 7d | on | on | 31.53% | 2.21 | 6.50% | 0.83 | -9.64% | 21 | 2.1% | 0.62 | 12.5% | fail |
| 2 | `4h_mom_l180_k2_r3d_reg_vol` | 180 | 2 | 3d | on | on | 28.04% | 2.03 | 4.30% | 0.54 | -13.03% | 44 | 2.9% | 0.76 | 12.5% | fail |
| 3 | `4h_mom_l180_k2_r3d_reg` | 180 | 2 | 3d | on | off | 71.18% | 1.98 | -1.70% | 0.02 | -25.67% | 41 | 2.3% | 2.24 | 12.5% | fail |
| 4 | `4h_mom_l60_k2_r7d_reg_vol` | 60 | 2 | 7d | on | on | 26.83% | 1.96 | 8.69% | 1.03 | -11.28% | 26 | 2.7% | 0.80 | 18.8% | fail |
| 5 | `4h_mom_l180_k2_r7d_reg` | 180 | 2 | 7d | on | off | 69.54% | 1.95 | 2.58% | 0.28 | -18.60% | 23 | 2.1% | 0.62 | 12.5% | fail |
| 6 | `4h_mom_l60_k3_r7d_reg_vol` | 60 | 3 | 7d | on | on | 24.09% | 1.92 | 13.01% | 1.46 | -8.86% | 33 | 2.5% | 1.10 | 18.8% | fail |
| 7 | `4h_mom_l30_k3_r7d` | 30 | 3 | 7d | off | off | 86.69% | 1.90 | -2.89% | 0.08 | -38.80% | 69 | 5.4% | 2.23 | 31.2% | fail |
| 8 | `4h_mom_l30_k2_r7d_reg` | 30 | 2 | 7d | on | off | 63.71% | 1.89 | 12.44% | 0.87 | -15.36% | 29 | 2.3% | 3.22 | 18.8% | fail |
| 9 | `4h_mom_l30_k2_r7d_reg_vol` | 30 | 2 | 7d | on | on | 25.14% | 1.88 | 11.91% | 1.34 | -9.09% | 26 | 2.7% | 0.66 | 18.8% | fail |
| 10 | `4h_mom_l180_k3_r7d_reg_vol` | 180 | 3 | 7d | on | on | 23.88% | 1.86 | 9.88% | 1.21 | -9.31% | 26 | 2.1% | 1.00 | 12.5% | fail |
| 11 | `4h_mom_l60_k2_r7d_reg` | 60 | 2 | 7d | on | off | 63.88% | 1.85 | 5.26% | 0.44 | -20.01% | 26 | 2.7% | 1.51 | 18.8% | fail |
| 12 | `4h_mom_l30_k2_r3d_reg` | 30 | 2 | 3d | on | off | 60.92% | 1.81 | -7.02% | -0.30 | -25.91% | 53 | 5.6% | 1.42 | 12.5% | fail |
| 13 | `4h_mom_l30_k2_r3d_reg_vol` | 30 | 2 | 3d | on | on | 24.21% | 1.81 | 0.26% | 0.10 | -13.00% | 55 | 5.8% | 0.62 | 18.8% | fail |
| 14 | `4h_mom_l60_k5_r7d_reg_vol` | 60 | 5 | 7d | on | on | 21.10% | 1.79 | 10.64% | 1.32 | -8.27% | 45 | 2.5% | 1.49 | 25.0% | fail |
| 15 | `4h_mom_l30_k3_r7d_reg` | 30 | 3 | 7d | on | off | 74.17% | 1.78 | 15.20% | 0.84 | -22.59% | 42 | 2.7% | 1.64 | 18.8% | fail |
| 16 | `4h_mom_l30_k3_r7d_vol` | 30 | 3 | 7d | off | on | 23.15% | 1.72 | 4.03% | 0.43 | -23.15% | 65 | 5.4% | 1.91 | 31.2% | fail |
| 17 | `4h_mom_l180_k2_r1d_reg` | 180 | 2 | 1d | on | off | 57.37% | 1.72 | -2.60% | -0.04 | -26.58% | 99 | 6.0% | 0.61 | 12.5% | fail |
| 18 | `4h_mom_l180_k3_r3d_reg` | 180 | 3 | 3d | on | off | 77.05% | 1.72 | -0.96% | 0.13 | -29.92% | 65 | 4.2% | 0.96 | 12.5% | fail |
| 19 | `4h_mom_l30_k5_r7d_reg_vol` | 30 | 5 | 7d | on | on | 19.92% | 1.70 | 10.09% | 1.25 | -8.16% | 50 | 2.5% | 2.06 | 18.8% | fail |
| 20 | `4h_mom_l60_k3_r7d_reg` | 60 | 3 | 7d | on | off | 74.65% | 1.69 | 12.96% | 0.73 | -22.02% | 36 | 2.3% | 1.11 | 18.8% | fail |
| 21 | `4h_mom_l180_k3_r3d_reg_vol` | 180 | 3 | 3d | on | on | 21.50% | 1.69 | 4.32% | 0.55 | -11.82% | 64 | 4.2% | 0.89 | 12.5% | fail |
| 22 | `4h_mom_l30_k3_r7d_reg_vol` | 30 | 3 | 7d | on | on | 20.55% | 1.68 | 12.02% | 1.37 | -9.29% | 39 | 2.7% | 1.71 | 18.8% | fail |
| 23 | `4h_mom_l30_k3_r3d_reg` | 30 | 3 | 3d | on | off | 72.04% | 1.67 | -1.04% | 0.12 | -29.51% | 76 | 5.8% | 0.96 | 12.5% | fail |
| 24 | `4h_mom_l60_k2_r3d_reg` | 60 | 2 | 3d | on | off | 55.54% | 1.65 | -1.08% | 0.05 | -21.26% | 49 | 4.8% | 1.30 | 18.8% | fail |
| 25 | `4h_mom_l90_k2_r3d_reg_vol` | 90 | 2 | 3d | on | on | 21.67% | 1.65 | 5.08% | 0.61 | -11.13% | 47 | 4.4% | 0.92 | 18.8% | fail |
| 26 | `4h_mom_l90_k2_r3d_reg` | 90 | 2 | 3d | on | off | 53.56% | 1.63 | 1.57% | 0.22 | -18.22% | 44 | 4.8% | 0.61 | 18.8% | fail |
| 27 | `4h_mom_l180_k2_r7d_vol` | 180 | 2 | 7d | off | on | 22.20% | 1.63 | 7.13% | 0.67 | -20.54% | 40 | 4.4% | 1.70 | 25.0% | fail |
| 28 | `4h_mom_l180_k5_r7d_reg_vol` | 180 | 5 | 7d | on | on | 18.97% | 1.63 | 7.72% | 1.01 | -8.71% | 41 | 2.7% | 1.55 | 18.8% | fail |
| 29 | `4h_mom_l30_k2_r1d_reg` | 30 | 2 | 1d | on | off | 51.55% | 1.62 | -7.83% | -0.38 | -29.70% | 142 | 13.9% | 1.34 | 12.5% | fail |
| 30 | `4h_mom_l90_k3_r7d_reg_vol` | 90 | 3 | 7d | on | on | 19.38% | 1.61 | 11.02% | 1.23 | -10.08% | 31 | 2.9% | 0.99 | 18.8% | fail |
| 31 | `4h_mom_l30_k2_r7d_vol` | 30 | 2 | 7d | off | on | 21.34% | 1.59 | 3.92% | 0.42 | -22.35% | 52 | 5.4% | 1.46 | 31.2% | fail |
| 32 | `4h_mom_l60_k2_r1d_reg` | 60 | 2 | 1d | on | off | 51.57% | 1.59 | -0.96% | 0.06 | -24.79% | 119 | 7.9% | 2.69 | 12.5% | fail |
| 33 | `4h_mom_l60_k3_r1d_reg` | 60 | 3 | 1d | on | off | 67.34% | 1.59 | -1.78% | 0.09 | -34.75% | 153 | 10.2% | 1.11 | 18.8% | fail |
| 34 | `4h_mom_l60_k2_r3d_reg_vol` | 60 | 2 | 3d | on | on | 20.67% | 1.58 | 1.84% | 0.27 | -12.33% | 53 | 5.2% | 0.75 | 18.8% | fail |
| 35 | `4h_mom_l180_k2_r7d` | 180 | 2 | 7d | off | off | 52.02% | 1.58 | -2.08% | 0.03 | -29.23% | 46 | 4.4% | 1.20 | 25.0% | fail |
| 36 | `4h_mom_l90_k3_r3d_reg` | 90 | 3 | 3d | on | off | 67.79% | 1.57 | 1.29% | 0.23 | -26.61% | 60 | 4.1% | 1.94 | 18.8% | fail |
| 37 | `4h_mom_l30_k5_r7d_reg` | 30 | 5 | 7d | on | off | 65.56% | 1.56 | 19.21% | 0.91 | -22.04% | 49 | 2.3% | 2.02 | 18.8% | fail |
| 38 | `4h_mom_l30_k2_r7d` | 30 | 2 | 7d | off | off | 49.21% | 1.55 | -2.27% | 0.01 | -29.16% | 54 | 5.4% | 1.55 | 31.2% | fail |
| 39 | `4h_mom_l60_k5_r7d_reg` | 60 | 5 | 7d | on | off | 68.62% | 1.55 | 6.75% | 0.45 | -25.43% | 49 | 2.3% | 1.92 | 18.8% | fail |
| 40 | `4h_mom_l90_k2_r7d_reg_vol` | 90 | 2 | 7d | on | on | 20.20% | 1.55 | 6.75% | 0.81 | -10.63% | 20 | 2.1% | 1.47 | 18.8% | fail |
| 41 | `4h_mom_l180_k3_r1d_reg` | 180 | 3 | 1d | on | off | 64.47% | 1.54 | -10.05% | -0.26 | -40.19% | 138 | 7.9% | 1.58 | 12.5% | fail |
| 42 | `4h_mom_l180_k3_r7d_reg` | 180 | 3 | 7d | on | off | 63.43% | 1.54 | 6.43% | 0.45 | -24.47% | 31 | 2.1% | 1.54 | 12.5% | fail |
| 43 | `4h_mom_l30_k3_r3d_reg_vol` | 30 | 3 | 3d | on | on | 18.69% | 1.51 | 4.39% | 0.56 | -11.40% | 79 | 5.6% | 2.00 | 18.8% | fail |
| 44 | `4h_mom_l60_k2_r7d_vol` | 60 | 2 | 7d | off | on | 19.82% | 1.51 | 2.89% | 0.33 | -22.24% | 50 | 5.2% | 2.20 | 31.2% | fail |
| 45 | `4h_mom_l90_k5_r3d_reg` | 90 | 5 | 3d | on | off | 66.76% | 1.50 | 1.63% | 0.27 | -34.25% | 83 | 4.2% | 2.10 | 12.5% | fail |
| 46 | `4h_mom_l180_k2_r1d_reg_vol` | 180 | 2 | 1d | on | on | 18.18% | 1.50 | 4.63% | 0.59 | -13.14% | 105 | 6.0% | 0.61 | 12.5% | fail |
| 47 | `4h_mom_l30_k3_r1d_reg` | 30 | 3 | 1d | on | off | 59.65% | 1.49 | -7.82% | -0.19 | -38.63% | 176 | 13.9% | 0.99 | 12.5% | fail |
| 48 | `4h_mom_l60_k2_r3d_vol` | 60 | 2 | 3d | off | on | 19.12% | 1.49 | 9.45% | 0.91 | -17.51% | 95 | 9.8% | 1.37 | 37.5% | fail |
| 49 | `4h_mom_l90_k2_r7d_reg` | 90 | 2 | 7d | on | off | 47.21% | 1.49 | -1.06% | 0.05 | -18.73% | 24 | 2.5% | 0.62 | 18.8% | fail |
| 50 | `4h_mom_l30_k5_r7d` | 30 | 5 | 7d | off | off | 62.37% | 1.47 | -4.40% | 0.08 | -43.38% | 88 | 5.2% | 2.49 | 25.0% | fail |
| 51 | `4h_mom_l90_k3_r7d_reg` | 90 | 3 | 7d | on | off | 59.66% | 1.47 | 1.19% | 0.22 | -26.21% | 34 | 2.9% | 1.00 | 18.8% | fail |
| 52 | `4h_mom_l90_k3_r3d_reg_vol` | 90 | 3 | 3d | on | on | 18.00% | 1.46 | 6.81% | 0.80 | -9.89% | 65 | 4.6% | 1.10 | 18.8% | fail |
| 53 | `4h_mom_l90_k5_r7d_reg_vol` | 90 | 5 | 7d | on | on | 16.24% | 1.46 | 9.36% | 1.16 | -9.02% | 47 | 2.9% | 1.48 | 18.8% | fail |
| 54 | `4h_mom_l60_k2_r3d` | 60 | 2 | 3d | off | off | 44.57% | 1.45 | 1.17% | 0.20 | -28.73% | 101 | 9.7% | 1.37 | 37.5% | fail |
| 55 | `4h_mom_l60_k5_r7d_vol` | 60 | 5 | 7d | off | on | 17.67% | 1.45 | -0.35% | 0.05 | -22.91% | 83 | 4.4% | 2.76 | 25.0% | fail |
| 56 | `4h_mom_l60_k3_r3d_reg` | 60 | 3 | 3d | on | off | 58.89% | 1.44 | 0.32% | 0.18 | -28.60% | 69 | 5.4% | 0.90 | 18.8% | fail |
| 57 | `4h_mom_l180_k3_r7d_vol` | 180 | 3 | 7d | off | on | 18.54% | 1.43 | 5.06% | 0.51 | -21.36% | 51 | 4.4% | 1.87 | 25.0% | fail |
| 58 | `4h_mom_l180_k2_r3d` | 180 | 2 | 3d | off | off | 43.62% | 1.42 | -0.60% | 0.11 | -30.98% | 87 | 6.4% | 1.30 | 31.2% | fail |
| 59 | `4h_mom_l60_k3_r3d_reg_vol` | 60 | 3 | 3d | on | on | 17.40% | 1.41 | 5.77% | 0.71 | -11.86% | 75 | 5.2% | 1.13 | 18.8% | fail |
| 60 | `4h_mom_l180_k5_r3d_reg` | 180 | 5 | 3d | on | off | 61.33% | 1.41 | 0.45% | 0.22 | -36.24% | 77 | 4.4% | 1.36 | 12.5% | fail |
| 61 | `4h_mom_l30_k5_r7d_vol` | 30 | 5 | 7d | off | on | 16.43% | 1.39 | 1.03% | 0.18 | -21.53% | 85 | 5.2% | 2.89 | 25.0% | fail |
| 62 | `4h_mom_l90_k2_r7d` | 90 | 2 | 7d | off | off | 43.52% | 1.39 | -1.81% | 0.04 | -29.44% | 47 | 4.6% | 1.24 | 31.2% | fail |
| 63 | `4h_mom_l60_k2_r7d` | 60 | 2 | 7d | off | off | 42.36% | 1.38 | -3.20% | -0.03 | -29.29% | 50 | 5.2% | 1.72 | 31.2% | fail |
| 64 | `4h_mom_l30_k3_r1d` | 30 | 3 | 1d | off | off | 52.48% | 1.36 | -11.26% | -0.28 | -45.05% | 298 | 24.1% | 1.78 | 31.2% | fail |
| 65 | `4h_mom_l60_k3_r1d` | 60 | 3 | 1d | off | off | 53.60% | 1.36 | -16.32% | -0.49 | -44.42% | 276 | 20.5% | 2.29 | 31.2% | fail |
| 66 | `4h_mom_l90_k2_r7d_vol` | 90 | 2 | 7d | off | on | 17.89% | 1.36 | 4.48% | 0.47 | -21.70% | 43 | 4.8% | 2.07 | 31.2% | fail |
| 67 | `4h_mom_l90_k3_r7d_vol` | 90 | 3 | 7d | off | on | 17.32% | 1.35 | 4.21% | 0.43 | -24.30% | 56 | 5.2% | 1.87 | 31.2% | fail |
| 68 | `4h_mom_l180_k5_r7d_reg` | 180 | 5 | 7d | on | off | 55.09% | 1.35 | 9.21% | 0.55 | -25.30% | 42 | 2.1% | 1.33 | 18.8% | fail |
| 69 | `4h_mom_l180_k2_r3d_vol` | 180 | 2 | 3d | off | on | 17.26% | 1.33 | 4.18% | 0.46 | -21.05% | 79 | 6.0% | 2.29 | 31.2% | fail |
| 70 | `4h_mom_l30_k5_r3d_reg` | 30 | 5 | 3d | on | off | 52.46% | 1.32 | 5.58% | 0.40 | -29.58% | 92 | 5.2% | 3.03 | 18.8% | fail |
| 71 | `4h_mom_l60_k2_r1d` | 60 | 2 | 1d | off | off | 39.66% | 1.32 | -18.33% | -0.93 | -39.23% | 216 | 17.6% | 1.83 | 25.0% | fail |
| 72 | `4h_mom_l90_k5_r7d_reg` | 90 | 5 | 7d | on | off | 53.72% | 1.32 | 11.23% | 0.62 | -24.65% | 48 | 2.5% | 1.53 | 18.8% | fail |
| 73 | `4h_mom_l180_k3_r1d_reg_vol` | 180 | 3 | 1d | on | on | 15.32% | 1.32 | 2.50% | 0.35 | -15.69% | 161 | 7.3% | 1.84 | 12.5% | fail |
| 74 | `4h_mom_l90_k2_r1d_reg` | 90 | 2 | 1d | on | off | 38.66% | 1.31 | 3.73% | 0.35 | -19.17% | 111 | 8.9% | 0.61 | 18.8% | fail |
| 75 | `4h_mom_l60_k3_r7d_vol` | 60 | 3 | 7d | off | on | 16.26% | 1.29 | 2.66% | 0.31 | -23.92% | 62 | 5.0% | 1.72 | 31.2% | fail |
| 76 | `4h_mom_l60_k5_r1d` | 60 | 5 | 1d | off | off | 52.89% | 1.28 | -7.46% | -0.04 | -48.75% | 319 | 19.7% | 2.84 | 31.2% | fail |
| 77 | `4h_mom_l90_k2_r3d` | 90 | 2 | 3d | off | off | 38.30% | 1.27 | 0.62% | 0.17 | -30.80% | 87 | 7.5% | 1.73 | 37.5% | fail |
| 78 | `4h_mom_l30_k5_r3d_reg_vol` | 30 | 5 | 3d | on | on | 13.89% | 1.25 | 4.07% | 0.53 | -10.72% | 108 | 5.4% | 1.57 | 18.8% | fail |
| 79 | `4h_mom_l60_k3_r3d` | 60 | 3 | 3d | off | off | 44.88% | 1.25 | -6.34% | -0.07 | -37.02% | 125 | 10.2% | 2.79 | 31.2% | fail |
| 80 | `4h_mom_l60_k5_r3d_reg` | 60 | 5 | 3d | on | off | 48.87% | 1.24 | 7.14% | 0.46 | -26.99% | 80 | 4.4% | 1.41 | 18.8% | fail |
| 81 | `4h_mom_l180_k3_r7d` | 180 | 3 | 7d | off | off | 46.25% | 1.24 | -5.28% | -0.01 | -39.40% | 62 | 4.4% | 1.70 | 25.0% | fail |
| 82 | `4h_mom_l180_k5_r7d_vol` | 180 | 5 | 7d | off | on | 14.69% | 1.24 | -0.41% | 0.04 | -21.18% | 70 | 4.6% | 3.70 | 25.0% | fail |
| 83 | `4h_mom_l90_k5_r1d_reg` | 90 | 5 | 1d | on | off | 48.48% | 1.22 | 1.71% | 0.28 | -36.95% | 172 | 8.7% | 2.57 | 18.8% | fail |
| 84 | `4h_mom_l60_k5_r1d_reg` | 60 | 5 | 1d | on | off | 46.76% | 1.21 | -0.50% | 0.18 | -34.74% | 176 | 10.6% | 1.50 | 12.5% | fail |
| 85 | `4h_mom_l30_k5_r1d_reg` | 30 | 5 | 1d | on | off | 45.21% | 1.20 | -1.67% | 0.13 | -37.30% | 199 | 11.8% | 2.27 | 25.0% | fail |
| 86 | `4h_mom_l90_k2_r3d_vol` | 90 | 2 | 3d | off | on | 15.21% | 1.20 | 8.19% | 0.81 | -20.35% | 85 | 7.7% | 1.26 | 37.5% | fail |
| 87 | `4h_mom_l90_k3_r1d_reg` | 90 | 3 | 1d | on | off | 44.05% | 1.20 | -1.77% | 0.10 | -33.96% | 150 | 11.0% | 3.04 | 18.8% | fail |
| 88 | `4h_mom_l60_k3_r7d` | 60 | 3 | 7d | off | off | 41.90% | 1.17 | -2.76% | 0.10 | -38.22% | 66 | 5.2% | 1.82 | 31.2% | fail |
| 89 | `4h_mom_l180_k3_r3d` | 180 | 3 | 3d | off | off | 42.42% | 1.17 | -8.51% | -0.17 | -40.43% | 121 | 8.1% | 1.73 | 31.2% | fail |
| 90 | `4h_mom_l60_k5_r7d` | 60 | 5 | 7d | off | off | 44.07% | 1.16 | -8.70% | -0.08 | -43.25% | 86 | 4.4% | 2.51 | 31.2% | fail |
| 91 | `4h_mom_l180_k5_r1d` | 180 | 5 | 1d | off | off | 45.62% | 1.16 | -7.48% | -0.05 | -45.73% | 304 | 15.8% | 2.97 | 31.2% | fail |
| 92 | `4h_mom_l30_k2_r1d_reg_vol` | 30 | 2 | 1d | on | on | 13.59% | 1.15 | 1.34% | 0.22 | -16.28% | 139 | 14.1% | 0.80 | 12.5% | fail |
| 93 | `4h_mom_l90_k5_r3d_reg_vol` | 90 | 5 | 3d | on | on | 12.63% | 1.15 | 5.63% | 0.68 | -10.97% | 98 | 4.4% | 3.04 | 18.8% | fail |
| 94 | `4h_mom_l30_k2_r3d` | 30 | 2 | 3d | off | off | 31.51% | 1.14 | 3.07% | 0.30 | -27.08% | 110 | 9.5% | 1.47 | 31.2% | fail |
| 95 | `4h_mom_l30_k3_r3d` | 30 | 3 | 3d | off | off | 39.80% | 1.14 | 1.50% | 0.25 | -36.90% | 136 | 10.4% | 1.70 | 37.5% | fail |
| 96 | `4h_mom_l90_k5_r7d_vol` | 90 | 5 | 7d | off | on | 12.80% | 1.12 | 0.20% | 0.10 | -22.75% | 72 | 4.2% | 2.51 | 25.0% | fail |
| 97 | `4h_mom_l60_k2_r1d_reg_vol` | 60 | 2 | 1d | on | on | 12.92% | 1.11 | 3.39% | 0.45 | -13.79% | 126 | 8.5% | 0.70 | 18.8% | fail |
| 98 | `4h_mom_l90_k5_r1d` | 90 | 5 | 1d | off | off | 41.49% | 1.11 | -5.07% | 0.05 | -47.49% | 315 | 17.2% | 2.78 | 31.2% | fail |
| 99 | `4h_mom_l180_k5_r3d_reg_vol` | 180 | 5 | 3d | on | on | 12.06% | 1.11 | 3.70% | 0.48 | -12.06% | 98 | 4.8% | 2.13 | 18.8% | fail |
| 100 | `4h_mom_l180_k3_r3d_vol` | 180 | 3 | 3d | off | on | 13.44% | 1.09 | 1.82% | 0.25 | -21.37% | 115 | 7.9% | 2.12 | 25.0% | fail |
| 101 | `4h_mom_l180_k5_r1d_reg` | 180 | 5 | 1d | on | off | 39.95% | 1.09 | -1.94% | 0.14 | -37.55% | 175 | 8.7% | 2.15 | 12.5% | fail |
| 102 | `4h_mom_l90_k3_r7d` | 90 | 3 | 7d | off | off | 36.98% | 1.07 | -0.96% | 0.16 | -39.76% | 59 | 5.2% | 1.68 | 31.2% | fail |
| 103 | `4h_mom_l30_k2_r1d` | 30 | 2 | 1d | off | off | 28.58% | 1.06 | -16.71% | -0.81 | -41.59% | 226 | 21.0% | 1.92 | 25.0% | fail |
| 104 | `4h_mom_l60_k3_r1d_reg_vol` | 60 | 3 | 1d | on | on | 11.98% | 1.06 | 5.74% | 0.71 | -14.12% | 168 | 10.6% | 1.20 | 18.8% | fail |
| 105 | `4h_mom_l60_k5_r3d_reg_vol` | 60 | 5 | 3d | on | on | 11.45% | 1.06 | 4.40% | 0.56 | -11.37% | 103 | 4.8% | 2.24 | 18.8% | fail |
| 106 | `4h_mom_l180_k2_r1d` | 180 | 2 | 1d | off | off | 28.94% | 1.05 | -14.11% | -0.69 | -39.20% | 190 | 10.4% | 2.33 | 31.2% | fail |
| 107 | `4h_mom_l180_k3_r1d` | 180 | 3 | 1d | off | off | 36.16% | 1.05 | -14.95% | -0.45 | -47.37% | 244 | 15.1% | 2.53 | 31.2% | fail |
| 108 | `4h_mom_l90_k2_r1d` | 90 | 2 | 1d | off | off | 28.10% | 1.02 | -4.26% | -0.09 | -34.93% | 196 | 14.1% | 2.11 | 31.2% | fail |
| 109 | `4h_mom_l30_k3_r1d_reg_vol` | 30 | 3 | 1d | on | on | 11.27% | 1.01 | 4.17% | 0.54 | -14.29% | 191 | 13.3% | 1.26 | 18.8% | fail |
| 110 | `4h_mom_l30_k3_r3d_vol` | 30 | 3 | 3d | off | on | 12.55% | 1.01 | 8.30% | 0.84 | -16.89% | 135 | 9.8% | 3.24 | 37.5% | fail |
| 111 | `4h_mom_l30_k2_r3d_vol` | 30 | 2 | 3d | off | on | 12.61% | 1.00 | 10.65% | 0.99 | -15.99% | 107 | 9.8% | 1.32 | 37.5% | fail |
| 112 | `4h_mom_l180_k5_r7d` | 180 | 5 | 7d | off | off | 32.96% | 0.98 | -7.32% | -0.03 | -41.65% | 82 | 4.4% | 3.16 | 25.0% | fail |
| 113 | `4h_mom_l30_k5_r1d` | 30 | 5 | 1d | off | off | 30.54% | 0.95 | -8.03% | -0.07 | -47.72% | 354 | 23.4% | 2.39 | 31.2% | fail |
| 114 | `4h_mom_l30_k3_r1d_vol` | 30 | 3 | 1d | off | on | 10.87% | 0.94 | -1.55% | -0.07 | -22.49% | 339 | 24.3% | 1.72 | 37.5% | fail |
| 115 | `4h_mom_l90_k5_r1d_reg_vol` | 90 | 5 | 1d | on | on | 9.56% | 0.93 | 5.72% | 0.72 | -12.83% | 207 | 9.1% | 2.13 | 18.8% | fail |
| 116 | `4h_mom_l60_k2_r1d_vol` | 60 | 2 | 1d | off | on | 10.70% | 0.91 | -8.56% | -0.75 | -25.42% | 246 | 18.5% | 1.54 | 37.5% | fail |
| 117 | `4h_mom_l60_k3_r3d_vol` | 60 | 3 | 3d | off | on | 10.55% | 0.89 | 4.79% | 0.53 | -18.10% | 121 | 9.5% | 3.00 | 37.5% | fail |
| 118 | `4h_mom_l60_k5_r3d_vol` | 60 | 5 | 3d | off | on | 9.53% | 0.89 | 3.37% | 0.42 | -17.76% | 174 | 9.3% | 3.42 | 31.2% | fail |
| 119 | `4h_mom_l60_k5_r3d` | 60 | 5 | 3d | off | off | 27.41% | 0.88 | -2.35% | 0.14 | -44.96% | 157 | 9.3% | 3.36 | 25.0% | fail |
| 120 | `4h_mom_l90_k2_r1d_reg_vol` | 90 | 2 | 1d | on | on | 9.72% | 0.87 | 7.77% | 0.92 | -10.92% | 117 | 8.7% | 0.64 | 18.8% | fail |
| 121 | `4h_mom_l60_k3_r1d_vol` | 60 | 3 | 1d | off | on | 9.75% | 0.86 | -2.64% | -0.17 | -23.03% | 320 | 19.7% | 2.25 | 37.5% | fail |
| 122 | `4h_mom_l90_k3_r1d` | 90 | 3 | 1d | off | off | 25.64% | 0.86 | -12.18% | -0.31 | -47.64% | 267 | 18.5% | 2.52 | 31.2% | fail |
| 123 | `4h_mom_l30_k5_r1d_reg_vol` | 30 | 5 | 1d | on | on | 8.25% | 0.82 | 3.74% | 0.50 | -13.71% | 258 | 13.3% | 1.55 | 18.8% | fail |
| 124 | `4h_mom_l180_k5_r3d` | 180 | 5 | 3d | off | off | 24.14% | 0.82 | -8.89% | -0.11 | -43.36% | 146 | 8.5% | 2.43 | 25.0% | fail |
| 125 | `4h_mom_l180_k5_r1d_reg_vol` | 180 | 5 | 1d | on | on | 8.07% | 0.80 | 2.73% | 0.38 | -13.37% | 216 | 10.2% | 2.03 | 18.8% | fail |
| 126 | `4h_mom_l180_k3_r1d_vol` | 180 | 3 | 1d | off | on | 8.83% | 0.79 | -2.95% | -0.20 | -24.43% | 297 | 14.3% | 2.42 | 31.2% | fail |
| 127 | `4h_mom_l60_k5_r1d_vol` | 60 | 5 | 1d | off | on | 8.02% | 0.78 | 2.08% | 0.28 | -20.39% | 404 | 20.1% | 3.58 | 37.5% | fail |
| 128 | `4h_mom_l60_k5_r1d_reg_vol` | 60 | 5 | 1d | on | on | 7.83% | 0.78 | 4.97% | 0.64 | -13.41% | 238 | 11.2% | 2.17 | 18.8% | fail |
| 129 | `4h_mom_l90_k3_r3d` | 90 | 3 | 3d | off | off | 21.53% | 0.78 | -5.73% | -0.05 | -41.20% | 121 | 8.7% | 2.35 | 37.5% | fail |
| 130 | `4h_mom_l90_k3_r1d_reg_vol` | 90 | 3 | 1d | on | on | 8.23% | 0.77 | 5.87% | 0.72 | -13.48% | 161 | 10.0% | 1.77 | 18.8% | fail |
| 131 | `4h_mom_l180_k5_r1d_vol` | 180 | 5 | 1d | off | on | 7.93% | 0.77 | 1.56% | 0.23 | -19.24% | 396 | 17.8% | 2.71 | 31.2% | fail |
| 132 | `4h_mom_l180_k2_r1d_vol` | 180 | 2 | 1d | off | on | 8.68% | 0.75 | -7.42% | -0.61 | -26.51% | 206 | 11.2% | 1.37 | 31.2% | fail |
| 133 | `4h_mom_l180_k5_r3d_vol` | 180 | 5 | 3d | off | on | 7.47% | 0.73 | 2.06% | 0.29 | -17.53% | 160 | 8.5% | 2.63 | 31.2% | fail |
| 134 | `4h_mom_l90_k3_r3d_vol` | 90 | 3 | 3d | off | on | 8.12% | 0.71 | 4.25% | 0.49 | -20.49% | 123 | 9.7% | 1.69 | 31.2% | fail |
| 135 | `4h_mom_l90_k5_r7d` | 90 | 5 | 7d | off | off | 18.06% | 0.71 | -7.34% | -0.02 | -43.78% | 83 | 4.4% | 2.80 | 31.2% | fail |
| 136 | `4h_mom_l30_k5_r3d` | 30 | 5 | 3d | off | off | 17.43% | 0.70 | -1.45% | 0.17 | -43.03% | 168 | 10.0% | 2.50 | 25.0% | fail |
| 137 | `4h_mom_l90_k5_r1d_vol` | 90 | 5 | 1d | off | on | 7.00% | 0.70 | 2.86% | 0.36 | -21.02% | 397 | 18.3% | 2.82 | 37.5% | fail |
| 138 | `4h_mom_l90_k2_r1d_vol` | 90 | 2 | 1d | off | on | 7.63% | 0.67 | -1.25% | -0.03 | -23.07% | 221 | 15.1% | 1.40 | 37.5% | fail |
| 139 | `4h_mom_l30_k2_r1d_vol` | 30 | 2 | 1d | off | on | 6.92% | 0.62 | -4.88% | -0.36 | -23.39% | 257 | 21.4% | 1.32 | 31.2% | fail |
| 140 | `4h_mom_l90_k5_r3d` | 90 | 5 | 3d | off | off | 11.49% | 0.58 | -2.39% | 0.13 | -41.99% | 155 | 8.9% | 2.39 | 31.2% | fail |
| 141 | `4h_mom_l30_k5_r1d_vol` | 30 | 5 | 1d | off | on | 5.49% | 0.57 | 1.69% | 0.24 | -19.79% | 441 | 24.3% | 2.84 | 37.5% | fail |
| 142 | `4h_mom_l90_k3_r1d_vol` | 90 | 3 | 1d | off | on | 5.34% | 0.52 | -2.36% | -0.15 | -24.50% | 314 | 19.3% | 1.73 | 37.5% | fail |
| 143 | `4h_mom_l90_k5_r3d_vol` | 90 | 5 | 3d | off | on | 4.89% | 0.51 | 4.26% | 0.51 | -17.69% | 162 | 8.7% | 3.16 | 31.2% | fail |
| 144 | `4h_mom_l30_k5_r3d_vol` | 30 | 5 | 3d | off | on | 3.74% | 0.41 | 5.45% | 0.62 | -16.23% | 184 | 10.4% | 2.76 | 31.2% | fail |

## On a phone, in plain words

I tested the 4-hour idea properly. Twelve big coins, checked every four hours, 144 different versions of it, with fees on the harsh side. The best version in the earlier half of the data made 6.50% a year in the later half, at a score of 0.83, with a -9.64% drawdown. That is not enough.

The problem is not the strategy — it is that I have already used up all the history. The idea came from looking at this exact window, so testing it on part of that same window is like checking your own homework. Sixteen months is also far too short: a good-looking score over sixteen months is usually luck, and with 144 versions tried you would need a score of about 2.6 to prove it is not luck. Nothing realistic reaches that.

So: this is not a yes. It is not a hard no either — it is unproven. The only test that can settle it is forward time on paper. If you want to keep it alive, the right move is to watch it run in simulation for six to twelve months and look again, not to put money in it now.

Nothing in the bot was changed: `bot.py`, `config.json`, the cron, the concurrency and the secrets are exactly as they were. No live or paper order was placed by this study.

## Reproduce

```
python research/fetch_daily_breadth.py --tf 4h   # 12-major 4h panel into results/cache
python research/momentum_4h.py                   # 144 configs x 3 cost levels
```

The engine is the same one calibrated against `research/rotation.py` for the daily study: signals are read at a bar's close and filled at the next bar's open, costs are charged per side on the traded notional, and the metrics are the shared `metrics()` in `daily_scan.py`. Two deliberate differences from the daily study: no ATR stop and no per-trade risk sizing (this lane holds a fixed-weight basket, so its risk comes from the 25% position cap), and the Sharpe annualisation is 2,190 bars a year instead of 365.
