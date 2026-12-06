# Strategy research -- 1Hour bars (income study)

_Generated 2026-12-06T09:52:53+00:00_

- Data: Coinbase Exchange 1h candles; BTC/USD, ETH/USD
- In-sample (parameters chosen here): 2017-01-01 to 2022-12-31
- Out-of-sample (touched once): 2023-01-01 to 2026-11-30
- Costs: 20 bps fee + 5 bps slippage **per side** (50 bps round trip)
- Risk: 1.0% of equity per trade, ATR stop, max 25% per position, long only, no leverage
- Deployment gate, declared before the run: positive IS **and** OOS, OOS Sharpe >= 0.50, >= 30 OOS trades, >= 50% of OOS months profitable

## Out-of-sample income table (2023-2026, after costs)

| Strategy | Params | CAGR | Sharpe | Max DD | Win% | Trades/yr | Avg hold | Months + | Worst streak | Avg month | $/mo on $1,000 | R/mo on R10,000 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| trend_ema | `{"fast": 30, "slow": 80, "trend_n": 200}` | -31.64% | -2.12 | -81.08% | 11.5% | 271.2 | 28h | 17.4% | 64 | -3.00% | -30.04 | -300.36 |
| range_mr | `{"adx_max": 20.0, "lookback": 72, "z_entry": 2.0}` | -3.91% | -1.72 | -15.03% | 33.8% | 19.7 | 8h | 15.2% | 8 | -0.34% | -3.36 | -33.61 |
| donchian_vol | `{"entry_n": 30, "exit_n": 20}` | -29.31% | -2.49 | -76.25% | 18.2% | 179.7 | 25h | 15.2% | 37 | -2.82% | -28.24 | -282.36 |
| pullback_ema | `{"fast": 34, "slow": 89, "time_stop": 24, "touch": 4, "trend_n": 200}` | -53.57% | -6.63 | -95.24% | 13.7% | 529.3 | 7h | 0.0% | 51 | -6.27% | -62.71 | -627.06 |
| rsi2_trend | `{"exit_rsi": 60, "rsi_entry": 5, "time_stop": 6, "trend_n": 200}` | -26.27% | -5.81 | -69.75% | 25.2% | 205.8 | 3h | 0.0% | 23 | -2.54% | -25.45 | -254.49 |
| squeeze_breakout | `{"exit_look": 10, "look": 20, "pct": 30, "time_stop": 48}` | -36.20% | -3.88 | -84.96% | 18.4% | 251.3 | 14h | 13.0% | 44 | -3.70% | -36.98 | -369.78 |

## Income per year on a fixed notional (compounding the average month)

| Strategy | $/yr on $1,000 | R/yr on R10,000 | Worst month | Best month |
|---|---|---|---|---|
| trend_ema | -306.46 | -3064.64 | -15.63% | +15.95% |
| range_mr | -39.59 | -395.95 | -2.92% | +1.47% |
| donchian_vol | -290.86 | -2908.65 | -10.49% | +9.62% |
| pullback_ema | -540.26 | -5402.65 | -14.94% | -1.12% |
| rsi2_trend | -266.07 | -2660.68 | -6.91% | -0.02% |
| squeeze_breakout | -363.74 | -3637.40 | -9.30% | +6.86% |

## In-sample vs out-of-sample (does it generalise?)

| Strategy | IS CAGR | IS Sharpe | IS trades | OOS CAGR | OOS Sharpe | OOS trades | Verdict |
|---|---|---|---|---|---|---|---|
| trend_ema | 9.66% | 0.43 | 1375 | -31.64% | -2.12 | 1061 | fails: negative out-of-sample; OOS Sharpe -2.12 < 0.50; 17.4% of months profitable (<50%) |
| range_mr | -6.00% | -1.79 | 106 | -3.91% | -1.72 | 77 | fails: negative in-sample; negative out-of-sample; OOS Sharpe -1.72 < 0.50; 15.2% of months profitable (<50%) |
| donchian_vol | -3.97% | 0.06 | 893 | -29.31% | -2.49 | 703 | fails: negative in-sample; negative out-of-sample; OOS Sharpe -2.49 < 0.50; 15.2% of months profitable (<50%) |
| pullback_ema | -38.81% | -1.71 | 3094 | -53.57% | -6.63 | 2071 | fails: negative in-sample; negative out-of-sample; OOS Sharpe -6.63 < 0.50; 0.0% of months profitable (<50%) |
| rsi2_trend | -26.93% | -3.65 | 1340 | -26.27% | -5.81 | 805 | fails: negative in-sample; negative out-of-sample; OOS Sharpe -5.81 < 0.50; 0.0% of months profitable (<50%) |
| squeeze_breakout | -30.17% | -1.54 | 1582 | -36.20% | -3.88 | 983 | fails: negative in-sample; negative out-of-sample; OOS Sharpe -3.88 < 0.50; 13.0% of months profitable (<50%) |

## Winner: none

No strategy cleared the deployment gate on this timeframe. Nothing was deployed.


## Every parameter set, both windows

| Strategy | Params | IS CAGR | IS Sharpe | IS Trades | OOS CAGR | OOS Sharpe | OOS Trades |
|---|---|---|---|---|---|---|---|
| trend_ema | `{"fast": 20, "slow": 50, "trend_n": 200}` | 9.6% | 0.42 | 1564 | -35.8% | -2.55 | 1188 |
| trend_ema | `{"fast": 30, "slow": 80, "trend_n": 200}` | 9.7% | 0.43 | 1375 | -31.6% | -2.12 | 1061 |
| trend_ema | `{"fast": 12, "slow": 26, "trend_n": 200}` | -1.9% | 0.13 | 2013 | -42.0% | -3.27 | 1479 |
| range_mr | `{"adx_max": 20.0, "lookback": 48, "z_entry": 1.8}` | -12.5% | -2.69 | 265 | -11.9% | -3.16 | 227 |
| range_mr | `{"adx_max": 20.0, "lookback": 48, "z_entry": 2.0}` | -8.7% | -2.06 | 205 | -7.8% | -2.41 | 175 |
| range_mr | `{"adx_max": 20.0, "lookback": 48, "z_entry": 2.2}` | -8.1% | -1.96 | 167 | -6.3% | -2.40 | 136 |
| range_mr | `{"adx_max": 25.0, "lookback": 48, "z_entry": 2.0}` | -12.4% | -2.33 | 336 | -9.3% | -2.28 | 253 |
| range_mr | `{"adx_max": 20.0, "lookback": 72, "z_entry": 2.0}` | -6.0% | -1.79 | 106 | -3.9% | -1.72 | 77 |
| donchian_vol | `{"entry_n": 30, "exit_n": 10}` | -6.3% | -0.28 | 948 | -26.2% | -2.55 | 731 |
| donchian_vol | `{"entry_n": 30, "exit_n": 20}` | -4.0% | 0.06 | 893 | -29.3% | -2.49 | 703 |
| donchian_vol | `{"entry_n": 55, "exit_n": 20}` | -3.6% | 0.06 | 759 | -27.4% | -2.45 | 610 |
| donchian_vol | `{"entry_n": 55, "exit_n": 10}` | -4.0% | -0.16 | 769 | -24.2% | -2.51 | 627 |
| donchian_vol | `{"entry_n": 80, "exit_n": 20}` | -4.2% | 0.04 | 687 | -24.9% | -2.24 | 533 |
| pullback_ema | `{"fast": 21, "slow": 55, "time_stop": 24, "touch": 3, "trend_n": 200}` | -46.1% | -2.10 | 3767 | -55.6% | -6.62 | 2377 |
| pullback_ema | `{"fast": 21, "slow": 55, "time_stop": 12, "touch": 3, "trend_n": 200}` | -57.6% | -3.12 | 4115 | -59.2% | -7.85 | 2589 |
| pullback_ema | `{"fast": 34, "slow": 89, "time_stop": 24, "touch": 4, "trend_n": 200}` | -38.8% | -1.71 | 3094 | -53.6% | -6.63 | 2071 |
| rsi2_trend | `{"exit_rsi": 60, "rsi_entry": 5, "time_stop": 6, "trend_n": 200}` | -26.9% | -3.65 | 1340 | -26.3% | -5.81 | 805 |
| rsi2_trend | `{"exit_rsi": 60, "rsi_entry": 10, "time_stop": 6, "trend_n": 200}` | -45.7% | -5.33 | 2723 | -47.0% | -8.24 | 1666 |
| rsi2_trend | `{"exit_rsi": 65, "rsi_entry": 15, "time_stop": 12, "trend_n": 200}` | -63.7% | -6.61 | 3919 | -62.7% | -9.19 | 2494 |
| squeeze_breakout | `{"exit_look": 10, "look": 20, "pct": 30, "time_stop": 48}` | -30.2% | -1.54 | 1582 | -36.2% | -3.88 | 983 |
| squeeze_breakout | `{"exit_look": 10, "look": 20, "pct": 50, "time_stop": 48}` | -37.0% | -1.66 | 2006 | -46.9% | -4.52 | 1366 |
| squeeze_breakout | `{"exit_look": 6, "look": 12, "pct": 35, "time_stop": 24}` | -41.2% | -2.25 | 2231 | -47.8% | -5.55 | 1420 |
