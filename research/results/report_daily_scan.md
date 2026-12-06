# Daily-scan / breadth study — does trading most days make money?

_Generated 2026-12-06T16:41:00+00:00_

- Universe: **78 USD pairs**, daily bars from Coinbase's public candles (free, no key — the same fallback feed `bot.py` already uses for Alpaca-listed names), filtered at each date to 30-day median dollar volume above $2M. Dead names included and tradeable before they collapsed: LUNA/USDT, FTT/USDT, SRM/USDT, MITH/USDT, PERL/USDT.
- In-sample (parameters chosen here only): 2017-01-01 → 2022-12-31
- Out-of-sample (measured once): 2023-01-01 → 2026-11-30
- Costs: **50 bps round trip** baseline (20 bps fee + 5 bps slippage per side), and every candidate re-run at 75 and 100 bps.
- Risk: 1% of equity risked per trade via an ATR stop, max 25% of equity per position, max 5 open positions, long only, no leverage.
- Liquidity filter applied at each point in time: 30-day median dollar volume > $2M.

**Gate declared before running:** positive IS CAGR, positive OOS CAGR, OOS Sharpe ≥ 0.50, ≥ 30 OOS trades, ≥ 50% of OOS months profitable, **and ≥ 40% of OOS days with at least one new entry**.

## Verdict

**FAIL — nothing cleared the gate.**

7 of the 28 configurations opened a trade on 40% or more of out-of-sample days. **0 of them made money.** The least bad was `bestof_k3_wide` at -3.61% a year (Sharpe -0.08, 45.0% of days); the worst was `rev_k5_l3_daily` at -56.78% a year.

The best out-of-sample result of any configuration was `rot_daily_k5_l30`: 16.54% a year, Sharpe 0.56, on **32.9% of days**. It still fails the gate on profitable months (39.1%) and turns negative at 100 bps round trip (-0.27% a year), so it lives only on cheap fills.

The existing weekly rotation, re-measured here with its exact target builder, gives 7.53% a year at Sharpe 0.50 — but it opens a new trade on only 9.0% of days. That is the edge that survives costs, and it is the opposite of a daily trading habit.

Every family's in-sample winner collapsed out of sample; the daily rotation fell from 90.6% a year in-sample to 16.5% out-of-sample, which is what overfitting looks like.

No bot behaviour was changed. `trend_ema` and `rotation` remain the defaults.

### The frontier: more trading days, less money

| New-entry days | Configs | Best OOS CAGR | Median OOS CAGR | Configs profitable |
|---|---|---|---|---|
| 0–10% | 6 | 7.53% | 3.23% | 4 |
| 10–25% | 11 | 10.46% | -13.26% | 2 |
| 25–40% | 4 | 16.54% | -6.94% | 1 |
| 40–100% | 7 | -3.61% | -6.39% | 0 |

## Selected configuration per family, in-sample vs out-of-sample

One configuration per family is chosen on **in-sample Sharpe only**, then read once out of sample. The frequency column is the share of out-of-sample days on which at least one new position was opened.

| Family | Selected config | IS CAGR | IS Sharpe | IS trades | OOS CAGR | OOS Sharpe | OOS DD | OOS trades | **% days with entry** | Avg open positions | OOS months + | Gate |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| xsec_momentum | `mom_k5_l90_weekly` | 67.50% | 1.07 | 429 | -17.32% | 0.08 | -81.5% | 447 | **8.6%** | 8.57 | 43.5% | fail |
| xsec_reversal | `rev_k5_l7_3day` | 35.86% | 0.80 | 891 | -43.72% | -0.65 | -93.8% | 1023 | **22.4%** | 6.37 | 41.3% | fail |
| rotation_daily | `rot_daily_k5_l30` | 90.57% | 1.34 | 1553 | 16.54% | 0.56 | -66.5% | 1829 | **32.9%** | 6.18 | 39.1% | fail |
| rotation_weekly_ref | `rot_weekly_k10_ref` | 36.64% | 1.78 | 537 | 7.53% | 0.50 | -25.5% | 737 | **9.0%** | 9.07 | 39.1% | fail |
| breakout | `brk_n20_x10_m3` | 3.56% | 0.34 | 165 | 4.20% | 0.36 | -27.4% | 140 | **8.1%** | 1.48 | 32.6% | fail |
| trend_scan | `trend_f12_s26_m5` | -3.38% | -0.06 | 385 | -13.26% | -0.53 | -56.7% | 354 | **16.6%** | 3.32 | 34.8% | fail |
| best_of | `bestof_k2` | 3.63% | 0.31 | 644 | -4.25% | -0.21 | -31.3% | 774 | **43.4%** | 2.21 | 41.3% | fail |

## Cost stress — the same selected configs at 50 / 75 / 100 bps round trip

If a strategy only works at the cheapest cost assumption, it does not work.

| Family | Config | 50 bps CAGR | 75 bps CAGR | 100 bps CAGR | 50 bps Sharpe | 75 bps Sharpe | 100 bps Sharpe |
|---|---|---|---|---|---|---|---|
| xsec_momentum | `mom_k5_l90_weekly` | -17.32% | -19.25% | -21.16% | 0.08 | 0.04 | 0.01 |
| xsec_reversal | `rev_k5_l7_3day` | -43.72% | -48.60% | -53.06% | -0.65 | -0.80 | -0.94 |
| rotation_daily | `rot_daily_k5_l30` | 16.54% | 7.83% | -0.27% | 0.56 | 0.44 | 0.32 |
| rotation_weekly_ref | `rot_weekly_k10_ref` | 7.53% | 6.52% | 5.52% | 0.50 | 0.45 | 0.39 |
| breakout | `brk_n20_x10_m3` | 4.20% | 3.57% | 2.95% | 0.36 | 0.32 | 0.28 |
| trend_scan | `trend_f12_s26_m5` | -13.26% | -14.38% | -15.49% | -0.53 | -0.58 | -0.64 |
| best_of | `bestof_k2` | -4.25% | -7.12% | -9.90% | -0.21 | -0.42 | -0.62 |

## Income view, out of sample after costs (50 bps)

| Family | Config | Avg month | Worst month | Months + | $/mo on $1,000 | R/mo on R10,000 | Trades/yr | Turnover/yr |
|---|---|---|---|---|---|---|---|---|
| xsec_momentum | `mom_k5_l90_weekly` | +0.88% | -33.89% | 43.5% | +8.75 | +87.52 | 114 | 384.3x |
| xsec_reversal | `rev_k5_l7_3day` | -3.21% | -32.08% | 41.3% | -32.11 | -321.07 | 262 | 418.3x |
| rotation_daily | `rot_daily_k5_l30` | +4.73% | -33.26% | 39.1% | +47.30 | +472.99 | 468 | 2334.0x |
| rotation_weekly_ref | `rot_weekly_k10_ref` | +0.81% | -9.62% | 39.1% | +8.14 | +81.44 | 188 | 33.0x |
| breakout | `brk_n20_x10_m3` | +0.44% | -5.54% | 32.6% | +4.43 | +44.34 | 36 | 4.9x |
| trend_scan | `trend_f12_s26_m5` | -0.96% | -11.63% | 34.8% | -9.65 | -96.51 | 90 | 6.6x |
| best_of | `bestof_k2` | -0.24% | -7.93% | 41.3% | -2.44 | -24.36 | 198 | 19.7x |

## Every configuration tried, out of sample

Cost stress is shown as OOS CAGR at each round-trip level; Sharpe is at 50 bps. All 3 × 28 combinations are in `trial_log.csv`.

| Candidate | Family | Params | IS CAGR | OOS CAGR 50 | OOS CAGR 75 | OOS CAGR 100 | OOS Sharpe | OOS trades | % days entry | Avg positions | Gate |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `mom_k3_l30_daily` | xsec_momentum | `{"look": 30, "rebal": 1, "top_k": 3}` | 48.50% | -21.88% | -29.19% | -35.81% | -0.06 | 1767 | 35.6% | 3.70 | fail |
| `mom_k5_l30_daily` | xsec_momentum | `{"look": 30, "rebal": 1, "top_k": 5}` | 57.48% | -6.59% | -14.50% | -21.76% | 0.26 | 2314 | 39.4% | 6.76 | fail |
| `mom_k3_l30_weekly` | xsec_momentum | `{"look": 30, "rebal": 7, "top_k": 3}` | 52.21% | -9.48% | -12.63% | -15.68% | 0.15 | 384 | 10.5% | 5.58 | fail |
| `mom_k5_l30_weekly` | xsec_momentum | `{"look": 30, "rebal": 7, "top_k": 5}` | 50.10% | -11.38% | -14.24% | -17.02% | 0.17 | 481 | 10.0% | 5.92 | fail |
| `mom_k3_l90_weekly` | xsec_momentum | `{"look": 90, "rebal": 7, "top_k": 3}` | 58.96% | -15.95% | -18.03% | -20.07% | 0.03 | 334 | 8.2% | 3.65 | fail |
| `mom_k5_l90_weekly` | xsec_momentum | `{"look": 90, "rebal": 7, "top_k": 5}` | 67.50% | -17.32% | -19.25% | -21.16% | 0.08 | 447 | 8.6% | 8.57 | fail |
| `mom_k5_l30_3day` | xsec_momentum | `{"look": 30, "rebal": 3, "top_k": 5}` | 61.00% | -17.74% | -21.83% | -25.77% | 0.06 | 974 | 18.5% | 7.11 | fail |
| `mom_k10_l30_weekly` | xsec_momentum | `{"look": 30, "rebal": 7, "top_k": 10}` | 24.02% | -26.98% | -28.86% | -30.66% | -0.26 | 768 | 10.3% | 7.89 | fail |
| `rev_k3_l3_daily` | xsec_reversal | `{"look": 3, "rebal": 1, "reverse": true, "top_k": 3}` | 8.09% | -46.28% | -58.37% | -67.74% | -0.80 | 2073 | 68.0% | 5.10 | fail |
| `rev_k5_l3_daily` | xsec_reversal | `{"look": 3, "rebal": 1, "reverse": true, "top_k": 5}` | 20.12% | -56.78% | -65.49% | -72.43% | -1.03 | 2548 | 59.9% | 6.80 | fail |
| `rev_k5_l7_3day` | xsec_reversal | `{"look": 7, "rebal": 3, "reverse": true, "top_k": 5}` | 35.86% | -43.72% | -48.60% | -53.06% | -0.65 | 1023 | 22.4% | 6.37 | fail |
| `rev_k3_l5_daily` | xsec_reversal | `{"look": 5, "rebal": 1, "reverse": true, "top_k": 3}` | 23.49% | -48.05% | -58.24% | -66.44% | -0.86 | 1984 | 64.5% | 3.91 | fail |
| `rot_daily_k5_l30` | rotation_daily | `{"look": 30, "rebal": 1, "regime": true, "top_k": 5}` | 90.57% | 16.54% | 7.83% | -0.27% | 0.56 | 1829 | 32.9% | 6.18 | fail |
| `rot_3day_k5_l30` | rotation_daily | `{"look": 30, "rebal": 3, "regime": true, "top_k": 5}` | 82.90% | -10.64% | -14.68% | -18.58% | 0.14 | 781 | 15.5% | 6.84 | fail |
| `rot_daily_k10_l30` | rotation_daily | `{"look": 30, "rebal": 1, "regime": true, "top_k": 10}` | 41.82% | -6.39% | -12.14% | -17.54% | 0.17 | 2505 | 42.0% | 8.52 | fail |
| `rot_daily_k3_l30` | rotation_daily | `{"look": 30, "rebal": 1, "regime": true, "top_k": 3}` | 80.40% | -7.30% | -14.63% | -21.38% | 0.15 | 1313 | 27.9% | 6.87 | fail |
| `rot_weekly_k10_ref` | rotation_weekly_ref | `{"look": 30, "rebal": 7, "regime": true, "top_k": 10, "vol_target": 0.2}` | 36.64% | 7.53% | 6.52% | 5.52% | 0.50 | 737 | 9.0% | 9.07 | fail |
| `brk_n20_x10_m5` | breakout | `{"entry_n": 20, "exit_n": 10, "max_pos": 5}` | 4.28% | 0.02% | -0.87% | -1.75% | 0.10 | 205 | 11.0% | 2.17 | fail |
| `brk_n55_x20_m5` | breakout | `{"entry_n": 55, "exit_n": 20, "max_pos": 5}` | 2.75% | 7.53% | 6.83% | 6.13% | 0.50 | 147 | 8.1% | 1.90 | fail |
| `brk_n20_x10_m3` | breakout | `{"entry_n": 20, "exit_n": 10, "max_pos": 3}` | 3.56% | 4.20% | 3.57% | 2.95% | 0.36 | 140 | 8.1% | 1.48 | fail |
| `brk_n55_x20_m3` | breakout | `{"entry_n": 55, "exit_n": 20, "max_pos": 3}` | 2.72% | 2.26% | 1.80% | 1.35% | 0.24 | 108 | 6.5% | 1.31 | fail |
| `brk_n20_x10_m8` | breakout | `{"entry_n": 20, "exit_n": 10, "max_pos": 8}` | 2.23% | 10.46% | 9.11% | 7.78% | 0.49 | 273 | 13.4% | 2.93 | fail |
| `trend_f12_s26_m5` | trend_scan | `{"fast": 12, "max_pos": 5, "slow": 26}` | -3.38% | -13.26% | -14.38% | -15.49% | -0.53 | 354 | 16.6% | 3.32 | fail |
| `trend_f20_s50_m5` | trend_scan | `{"fast": 20, "max_pos": 5, "slow": 50}` | -7.34% | -13.75% | -14.82% | -15.88% | -0.56 | 337 | 15.3% | 3.65 | fail |
| `trend_f12_s26_m8` | trend_scan | `{"fast": 12, "max_pos": 8, "slow": 26}` | -8.78% | -20.26% | -21.79% | -23.29% | -0.56 | 513 | 21.9% | 4.64 | fail |
| `bestof_k2` | best_of | `{"hysteresis": 3, "top_k": 2}` | 3.63% | -4.25% | -7.12% | -9.90% | -0.21 | 774 | 43.4% | 2.21 | fail |
| `bestof_k3` | best_of | `{"hysteresis": 3, "top_k": 3}` | -0.34% | -4.93% | -8.66% | -12.23% | -0.17 | 1011 | 49.7% | 2.78 | fail |
| `bestof_k3_wide` | best_of | `{"hysteresis": 5, "top_k": 3}` | -0.36% | -3.61% | -6.97% | -10.21% | -0.08 | 903 | 45.0% | 2.93 | fail |

## Multiple testing — how many shots were taken

**28 configurations** were evaluated out of sample, each at three cost levels (all in `trial_log.csv`). Correcting for that search:

| Family | Selected | OOS Sharpe | p (uncorrected) | p (Bonferroni) | Sharpe needed to survive correction |
|---|---|---|---|---|---|
| xsec_momentum | `mom_k5_l90_weekly` | 0.08 | 0.874 | 1.000 | 1.58 |
| xsec_reversal | `rev_k5_l7_3day` | -0.65 | 0.199 | 1.000 | 1.58 |
| rotation_daily | `rot_daily_k5_l30` | 0.56 | 0.268 | 1.000 | 1.58 |
| rotation_weekly_ref | `rot_weekly_k10_ref` | 0.50 | 0.323 | 1.000 | 1.58 |
| breakout | `brk_n20_x10_m3` | 0.36 | 0.476 | 1.000 | 1.58 |
| trend_scan | `trend_f12_s26_m5` | -0.53 | 0.294 | 1.000 | 1.58 |
| best_of | `bestof_k2` | -0.21 | 0.678 | 1.000 | 1.58 |

Out of sample is 3.91 years, so a Sharpe above roughly 1.58 is what chance alone would need to be beaten before any claim of skill once 28 strategies were tried. A Sharpe of 0.8–1.0 over this window is *not* statistically distinguishable from luck.

## Supplementary: 4h and 1h bars (informational, not eligible for the gate)

4h breadth is limited to 12 majors from 2022-12 (Coinbase 4h history is too slow to page for 77 pairs); 1h is only BTC/ETH/SOL. These windows are shorter than the pre-declared IS/OOS split, so they cannot pass or fail the gate — they are here so the answer covers intraday scanning explicitly. `report_1hour.md` already showed 1h scanning of two symbols losing 30–50% a year after costs.

| Candidate | Bar size | Days | CAGR | Sharpe | Trades | % days entry | Avg positions |
|---|---|---|---|---|---|---|---|
| `4h_mom_k5_l90_daily` | 4h | 1461 | 12.78% | 0.60 | 1083 | 19.8% | 3.28 |
| `4h_brk_n30_x10_m5` | 4h | 1461 | 5.17% | 0.41 | 398 | 18.4% | 1.13 |
| `1h_brk_n30_x10_m3` | 1h | 3621 | -16.41% | -1.10 | 1860 | 32.5% | 0.37 |
| `1h_trend_f24_s96_m3` | 1h | 3621 | -50.20% | -3.28 | 2433 | 24.9% | 0.40 |

## On a phone, in plain words

I tested your idea properly: 78 coins, checked once a day, 28 different ways of picking what to buy, over nine years of data, with fees on the harsh side. The answer is no. Of the 7 versions that opened a trade on 40% or more of days, 0 made money after fees. The more it traded, the more it lost — the most active version (68% of days) lost about 46% a year.

The best of all of them made 16.5% a year but only opened a trade on 33% of days, and that number disappears if fees are higher than assumed. The existing weekly rotation still makes about 7.5% a year and trades roughly once every eleven days.

Your instinct about wasted opportunity is half right. It is not that the bot looks too rarely — it is that two coins cannot produce enough setups. Watching 78 coins once a day does find trades, but forcing one on the quiet days is exactly what the fees feed on. On the days when nothing qualifies, the right trade is no trade.

One lead, and it is only a lead: checking the 12 biggest coins every 4 hours made 12.8% a year after fees over the last four years (Sharpe 0.60, a trade on 20% of days). That window was not part of the pre-declared test, so it needs its own honest test before anyone trusts it — but it is the one place where more frequent checking did not fall apart.

Nothing in the bot was changed. The paper account keeps running the systems that already passed: `trend_ema` on BTC/ETH and the weekly rotation.


## Reproduce

```
python research/fetch_daily_breadth.py          # daily history, 78 pairs
python research/fetch_daily_breadth.py --tf 4h  # 12-major 4h panel
python research/daily_scan.py                   # 3 costs x 28 configs
```

The backtester was calibrated against the existing `research/rotation.py`: fed identical target weights, both engines produce the same OOS CAGR (7.53%) and daily returns with a correlation of 1.000. The `rot_weekly_k10_ref` row uses `rotation.compute_targets` unchanged, so it is a like-for-like re-measurement of the published lane rather than a lookalike.
