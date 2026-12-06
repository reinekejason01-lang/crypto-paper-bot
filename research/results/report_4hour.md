# Strategy research -- 4Hour bars (income study)

_Generated 2026-12-06T09:51:28+00:00_

- Data: Coinbase Exchange 1h candles resampled to 4Hour; BTC/USD, ETH/USD
- In-sample (parameters chosen here): 2017-01-01 to 2022-12-31
- Out-of-sample (touched once): 2023-01-01 to 2026-11-30
- Costs: 20 bps fee + 5 bps slippage **per side** (50 bps round trip)
- Risk: 1.0% of equity per trade, ATR stop, max 25% per position, long only, no leverage
- Deployment gate, declared before the run: positive IS **and** OOS, OOS Sharpe >= 0.50, >= 30 OOS trades, >= 50% of OOS months profitable

## Out-of-sample income table (2023-2026, after costs)

| Strategy | Params | CAGR | Sharpe | Max DD | Win% | Trades/yr | Avg hold | Months + | Worst streak | Avg month | $/mo on $1,000 | R/mo on R10,000 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| trend_ema | `{"fast": 12, "slow": 26, "trend_n": 200}` | -0.55% | 0.03 | -22.20% | 18.3% | 81.0 | 81h | 37.0% | 21 | 0.07% | +0.72 | +7.17 |
| range_mr | `{"adx_max": 20.0, "lookback": 48, "z_entry": 2.0}` | 0.59% | 0.28 | -4.34% | 67.7% | 7.9 | 33h | 26.1% | 4 | 0.05% | +0.53 | +5.27 |
| donchian_vol | `{"entry_n": 55, "exit_n": 20}` | -0.51% | 0.01 | -17.00% | 23.4% | 31.7 | 122h | 32.6% | 12 | 0.02% | +0.24 | +2.37 |
| pullback_ema | `{"fast": 21, "slow": 55, "time_stop": 24, "touch": 3, "trend_n": 200}` | -15.93% | -1.56 | -49.41% | 18.2% | 141.9 | 28h | 21.7% | 30 | -1.40% | -14.00 | -139.97 |
| rsi2_trend | `{"exit_rsi": 60, "rsi_entry": 5, "time_stop": 6, "trend_n": 200}` | -8.37% | -2.05 | -28.97% | 43.1% | 53.4 | 13h | 28.3% | 8 | -0.73% | -7.33 | -73.32 |
| squeeze_breakout | `{"exit_look": 10, "look": 20, "pct": 30, "time_stop": 48}` | -15.59% | -1.27 | -48.55% | 18.2% | 80.3 | 55h | 26.1% | 26 | -1.29% | -12.88 | -128.80 |

## Income per year on a fixed notional (compounding the average month)

| Strategy | $/yr on $1,000 | R/yr on R10,000 | Worst month | Best month |
|---|---|---|---|---|
| trend_ema | +8.64 | +86.41 | -7.14% | +19.27% |
| range_mr | +6.34 | +63.45 | -2.93% | +1.89% |
| donchian_vol | +2.85 | +28.47 | -6.26% | +15.04% |
| pullback_ema | -155.62 | -1556.21 | -9.66% | +11.73% |
| rsi2_trend | -84.52 | -845.25 | -4.79% | +1.48% |
| squeeze_breakout | -144.06 | -1440.64 | -11.20% | +14.59% |

## In-sample vs out-of-sample (does it generalise?)

| Strategy | IS CAGR | IS Sharpe | IS trades | OOS CAGR | OOS Sharpe | OOS trades | Verdict |
|---|---|---|---|---|---|---|---|
| trend_ema | 28.90% | 1.36 | 434 | -0.55% | 0.03 | 317 | fails: negative out-of-sample; OOS Sharpe 0.03 < 0.50; 37.0% of months profitable (<50%) |
| range_mr | -1.35% | -0.66 | 30 | 0.59% | 0.28 | 31 | fails: negative in-sample; OOS Sharpe 0.28 < 0.50; 26.1% of months profitable (<50%) |
| donchian_vol | 18.71% | 1.08 | 160 | -0.51% | 0.01 | 124 | fails: negative out-of-sample; OOS Sharpe 0.01 < 0.50; 32.6% of months profitable (<50%) |
| pullback_ema | 15.88% | 1.15 | 763 | -15.93% | -1.56 | 555 | fails: negative out-of-sample; OOS Sharpe -1.56 < 0.50; 21.7% of months profitable (<50%) |
| rsi2_trend | -9.43% | -1.90 | 333 | -8.37% | -2.05 | 209 | fails: negative in-sample; negative out-of-sample; OOS Sharpe -2.05 < 0.50; 28.3% of months profitable (<50%) |
| squeeze_breakout | 13.80% | 0.84 | 407 | -15.59% | -1.27 | 314 | fails: negative out-of-sample; OOS Sharpe -1.27 < 0.50; 26.1% of months profitable (<50%) |

## Winner: none

No strategy cleared the deployment gate on this timeframe. Nothing was deployed.


## Every parameter set, both windows

| Strategy | Params | IS CAGR | IS Sharpe | IS Trades | OOS CAGR | OOS Sharpe | OOS Trades |
|---|---|---|---|---|---|---|---|
| trend_ema | `{"fast": 20, "slow": 50, "trend_n": 200}` | 32.7% | 1.04 | 341 | 2.2% | 0.22 | 238 |
| trend_ema | `{"fast": 30, "slow": 80, "trend_n": 200}` | 39.3% | 1.17 | 297 | 2.0% | 0.21 | 206 |
| trend_ema | `{"fast": 12, "slow": 26, "trend_n": 200}` | 28.9% | 1.36 | 434 | -0.5% | 0.03 | 317 |
| range_mr | `{"adx_max": 20.0, "lookback": 48, "z_entry": 1.8}` | -2.0% | -0.85 | 38 | 0.4% | 0.17 | 39 |
| range_mr | `{"adx_max": 20.0, "lookback": 48, "z_entry": 2.0}` | -1.4% | -0.66 | 30 | 0.6% | 0.28 | 31 |
| range_mr | `{"adx_max": 20.0, "lookback": 48, "z_entry": 2.2}` | -1.3% | -0.78 | 21 | 0.2% | 0.12 | 25 |
| range_mr | `{"adx_max": 25.0, "lookback": 48, "z_entry": 2.0}` | -3.4% | -1.05 | 69 | -0.1% | -0.01 | 48 |
| range_mr | `{"adx_max": 20.0, "lookback": 72, "z_entry": 2.0}` | -0.1% | -0.17 | 9 | -1.1% | -0.55 | 20 |
| donchian_vol | `{"entry_n": 30, "exit_n": 10}` | 14.1% | 0.90 | 210 | -1.4% | -0.07 | 152 |
| donchian_vol | `{"entry_n": 30, "exit_n": 20}` | 17.8% | 1.01 | 192 | -0.1% | 0.05 | 140 |
| donchian_vol | `{"entry_n": 55, "exit_n": 20}` | 18.7% | 1.08 | 160 | -0.5% | 0.01 | 124 |
| donchian_vol | `{"entry_n": 55, "exit_n": 10}` | 14.1% | 0.94 | 176 | -2.5% | -0.20 | 135 |
| donchian_vol | `{"entry_n": 80, "exit_n": 20}` | 14.6% | 0.93 | 149 | -0.7% | -0.00 | 115 |
| pullback_ema | `{"fast": 21, "slow": 55, "time_stop": 24, "touch": 3, "trend_n": 200}` | 15.9% | 1.15 | 763 | -15.9% | -1.56 | 555 |
| pullback_ema | `{"fast": 21, "slow": 55, "time_stop": 12, "touch": 3, "trend_n": 200}` | 6.0% | 0.57 | 853 | -18.4% | -2.00 | 610 |
| pullback_ema | `{"fast": 34, "slow": 89, "time_stop": 24, "touch": 4, "trend_n": 200}` | 5.1% | 0.47 | 629 | -13.9% | -1.52 | 450 |
| rsi2_trend | `{"exit_rsi": 60, "rsi_entry": 5, "time_stop": 6, "trend_n": 200}` | -9.4% | -1.90 | 333 | -8.4% | -2.05 | 209 |
| rsi2_trend | `{"exit_rsi": 60, "rsi_entry": 10, "time_stop": 6, "trend_n": 200}` | -17.6% | -2.55 | 667 | -15.2% | -2.86 | 427 |
| rsi2_trend | `{"exit_rsi": 65, "rsi_entry": 15, "time_stop": 12, "trend_n": 200}` | -25.0% | -2.88 | 944 | -22.2% | -2.96 | 619 |
| squeeze_breakout | `{"exit_look": 10, "look": 20, "pct": 30, "time_stop": 48}` | 13.8% | 0.84 | 407 | -15.6% | -1.27 | 314 |
| squeeze_breakout | `{"exit_look": 10, "look": 20, "pct": 50, "time_stop": 48}` | 12.2% | 0.71 | 482 | -16.6% | -1.22 | 376 |
| squeeze_breakout | `{"exit_look": 6, "look": 12, "pct": 35, "time_stop": 24}` | 5.3% | 0.42 | 562 | -15.5% | -1.33 | 389 |
