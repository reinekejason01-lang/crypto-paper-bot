# CRT and ORB re-measured on our own venue

Generated 2026-12-07T11:28:55+00:00 by `research/orb_crt_etf.py`. Data is Yahoo's
free 5-minute regular-session series (about 60 calendar days, the whole history
that endpoint serves) plus two years of hourly bars for the bias readings.

## Verdict

crt_bias_ema is the best of the locked CRT runs on this venue at
-2.8 bps per trade (n=39, standard error
6.4 bps). Read the standard error before the average: an
edge has to be several times its own error before it is more than a story.

## Data and measured cost

| Symbol | Sessions | 5m bars | Span | Spread (bps) | Round trip (bps) |
| :--- | ---: | ---: | :--- | ---: | ---: |
| QQQ | 60 | 4645 | 2026-09-11 -> 2026-12-04 | 3.84 | 5.84 |
| SPY | 60 | 4643 | 2026-09-11 -> 2026-12-04 | 3.49 | 5.49 |
| DIA | 60 | 4643 | 2026-09-11 -> 2026-12-04 | 2.06 | 4.06 |
| GLD | 60 | 4643 | 2026-09-11 -> 2026-12-04 | 5.05 | 7.05 |

Cost model: zero commission, 1.0 bps slippage per side, spread
measured per symbol with Roll's estimator on the 5-minute closes. The round trip
is 2 x (slip + spread/2) and is charged once per side by `execution.Costs`, the
same object the risk gate uses.

## Every locked run, net, pooled over the four ETFs

| Run | Rules | Trades | Win | Avg net bps | SE | Sum net bps | Avg net R | Net $ |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| crt | CRT stop=c2_far target=1.5R | 91 | 34.1% | -6.7 | 4.7 | -606.7 | -0.271 | $-151.67 |
| crt_bias_struct | CRT bias=structure stop=c2_far target=1.5R | 20 | 30.0% | -15.7 | 6.5 | -313.5 | -0.449 | $-78.36 |
| crt_bias_ema | CRT bias=ema stop=c2_far target=1.5R | 39 | 38.5% | -2.8 | 6.4 | -108.8 | -0.164 | $-27.19 |
| orb | ORB stop=wick target=1.5R | 221 | 33.9% | -5.7 | 1.3 | -1258.7 | -1.465 | $-314.68 |
| orb_bias_structure | ORB bias=structure stop=wick target=1.5R | 91 | 38.5% | -4.9 | 1.8 | -441.9 | -1.969 | $-110.47 |
| orb_bias_ema | ORB bias=ema stop=wick target=1.5R | 158 | 34.8% | -5.7 | 1.4 | -908.2 | -1.483 | $-227.05 |
| orb_mid | ORB stop=mid target=1.5R | 226 | 42.5% | +0.3 | 3.6 | +60.2 | -0.129 | $+15.04 |
| orb_mid_bias_structure | ORB bias=structure stop=mid target=1.5R | 94 | 47.9% | +6.0 | 5.6 | +562.4 | -0.059 | $+140.60 |
| orb_mid_bias_ema | ORB bias=ema stop=mid target=1.5R | 163 | 46.0% | +4.1 | 4.3 | +660.7 | -0.028 | $+165.18 |
| orb_2r | ORB stop=wick target=2R | 221 | 35.3% | -4.1 | 1.6 | -902.5 | -1.325 | $-225.62 |
| orb_2r_bias_structure | ORB bias=structure stop=wick target=2R | 91 | 38.5% | -2.6 | 2.2 | -235.7 | -1.760 | $-58.92 |
| orb_2r_bias_ema | ORB bias=ema stop=wick target=2R | 158 | 36.7% | -4.1 | 1.7 | -640.8 | -1.322 | $-160.20 |
| orb_90m | ORB stop=wick exit=90m | 221 | 34.8% | -4.9 | 1.3 | -1081.7 | -1.427 | $-270.43 |
| orb_90m_bias_structure | ORB bias=structure stop=wick exit=90m | 91 | 38.5% | -4.3 | 1.8 | -395.0 | -1.938 | $-98.75 |
| orb_90m_bias_ema | ORB bias=ema stop=wick exit=90m | 158 | 34.8% | -5.2 | 1.4 | -824.5 | -1.461 | $-206.12 |

`$` assumes $10,000 equity, 1% risk per trade, and a 25% per-position cap, with
no compounding. Gross is the same number with the cost line removed.

## CRT per market

| Symbol | Trades | Win | Avg net bps | Sum net bps | Net $ |
| :--- | ---: | ---: | ---: | ---: | ---: |
| QQQ | 23 | 26.1% | -9.7 | -223.2 | $-55.81 |
| SPY | 22 | 27.3% | -5.6 | -122.5 | $-30.62 |
| DIA | 18 | 38.9% | -6.3 | -112.6 | $-28.14 |
| GLD | 28 | 42.9% | -5.3 | -148.4 | $-37.11 |

## Buy and hold, same period

| Symbol | Gross bps | Net bps | Sessions |
| :--- | ---: | ---: | ---: |
| QQQ | -851 | -856.9 | 60 |
| SPY | -478 | -483.7 | 60 |
| DIA | -336 | -339.8 | 60 |
| GLD | -1384 | -1390.7 | 60 |

## Sensitivity

- Entry fill: next-open (the default, no lookahead) gives
  -2.8 bps; close-fill (optimistic) gives
  -0.8 bps over n=36.

## What this can and cannot say

- It can say whether a rule that was killed by 8 bps of cost is still negative
  when the cost is about a third of that.
- It cannot prove an edge: ~60 sessions in one regime, four correlated ETFs,
  and a handful of trades per market. Treat the pooled average as an estimate
  with the stated error, not a result.
- The forward paper record in `paper/orb_crt_equity.csv` is the evidence that
  counts, starting from the day the lane was enabled.
