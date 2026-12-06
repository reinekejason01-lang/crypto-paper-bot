# Strategy research -- 1Day bars (income study)

_Generated 2026-12-06T09:49:41+00:00_

- Data: Coinbase Exchange 1h candles resampled to 1Day; BTC/USD, ETH/USD
- In-sample (parameters chosen here): 2017-01-01 to 2022-12-31
- Out-of-sample (touched once): 2023-01-01 to 2026-11-30
- Costs: 20 bps fee + 5 bps slippage **per side** (50 bps round trip)
- Risk: 1.0% of equity per trade, ATR stop, max 25% per position, long only, no leverage
- Deployment gate, declared before the run: positive IS **and** OOS, OOS Sharpe >= 0.50, >= 30 OOS trades, >= 50% of OOS months profitable

## Out-of-sample income table (2023-2026, after costs)

| Strategy | Params | CAGR | Sharpe | Max DD | Win% | Trades/yr | Avg hold | Months + | Worst streak | Avg month | $/mo on $1,000 | R/mo on R10,000 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| trend_ema | `{"fast": 12, "slow": 26, "trend_n": 200}` | 5.48% | 0.68 | -9.89% | 28.9% | 9.7 | 631h | 32.6% | 8 | 0.48% | +4.85 | +48.51 |
| range_mr | `{"adx_max": 20.0, "lookback": 48, "z_entry": 1.8}` | -0.76% | -0.80 | -3.79% | 16.7% | 1.5 | 172h | 4.3% | 5 | -0.06% | -0.64 | -6.42 |
| donchian_vol | `{"entry_n": 30, "exit_n": 20}` | 2.01% | 0.33 | -14.77% | 30.0% | 5.1 | 883h | 21.7% | 10 | 0.19% | +1.92 | +19.23 |

## Income per year on a fixed notional (compounding the average month)

| Strategy | $/yr on $1,000 | R/yr on R10,000 | Worst month | Best month |
|---|---|---|---|---|
| trend_ema | +59.79 | +597.88 | -4.78% | +9.26% |
| range_mr | -7.68 | -76.80 | -2.82% | +0.65% |
| donchian_vol | +23.33 | +233.26 | -4.83% | +11.18% |

## In-sample vs out-of-sample (does it generalise?)

| Strategy | IS CAGR | IS Sharpe | IS trades | OOS CAGR | OOS Sharpe | OOS trades | Verdict |
|---|---|---|---|---|---|---|---|
| trend_ema | 17.42% | 1.17 | 45 | 5.48% | 0.68 | 38 | fails: 32.6% of months profitable (<50%) |
| range_mr | -0.18% | -0.34 | 4 | -0.76% | -0.80 | 6 | fails: negative in-sample; negative out-of-sample; OOS Sharpe -0.80 < 0.50; only 6 OOS trades (<30); 4.3% of months profitable (<50%) |
| donchian_vol | 10.67% | 0.81 | 19 | 2.01% | 0.33 | 20 | fails: OOS Sharpe 0.33 < 0.50; only 20 OOS trades (<30); 21.7% of months profitable (<50%) |

## Winner: none

No strategy cleared the deployment gate on this timeframe. Nothing was deployed.


## Every parameter set, both windows

| Strategy | Params | IS CAGR | IS Sharpe | IS Trades | OOS CAGR | OOS Sharpe | OOS Trades |
|---|---|---|---|---|---|---|---|
| trend_ema | `{"fast": 20, "slow": 50, "trend_n": 200}` | 18.3% | 1.02 | 33 | 5.8% | 0.61 | 26 |
| trend_ema | `{"fast": 30, "slow": 80, "trend_n": 200}` | 13.9% | 0.76 | 22 | 3.9% | 0.41 | 28 |
| trend_ema | `{"fast": 12, "slow": 26, "trend_n": 200}` | 17.4% | 1.17 | 45 | 5.5% | 0.68 | 38 |
| range_mr | `{"adx_max": 20.0, "lookback": 48, "z_entry": 1.8}` | -0.2% | -0.34 | 4 | -0.8% | -0.80 | 6 |
| range_mr | `{"adx_max": 20.0, "lookback": 48, "z_entry": 2.0}` | -0.2% | -0.34 | 4 | -0.6% | -0.67 | 5 |
| range_mr | `{"adx_max": 20.0, "lookback": 48, "z_entry": 2.2}` | -0.2% | -0.48 | 2 | -0.6% | -0.67 | 5 |
| range_mr | `{"adx_max": 25.0, "lookback": 48, "z_entry": 2.0}` | -0.5% | -0.58 | 7 | -0.7% | -0.43 | 15 |
| range_mr | `{"adx_max": 20.0, "lookback": 72, "z_entry": 2.0}` | 0.0% | 0.00 | 0 | -0.2% | -0.45 | 1 |
| donchian_vol | `{"entry_n": 30, "exit_n": 10}` | 7.4% | 0.76 | 30 | 3.0% | 0.55 | 17 |
| donchian_vol | `{"entry_n": 30, "exit_n": 20}` | 10.7% | 0.81 | 19 | 2.0% | 0.33 | 20 |
| donchian_vol | `{"entry_n": 55, "exit_n": 20}` | 10.7% | 0.81 | 15 | 2.2% | 0.37 | 16 |
| donchian_vol | `{"entry_n": 55, "exit_n": 10}` | 7.5% | 0.77 | 26 | 2.8% | 0.52 | 14 |
| donchian_vol | `{"entry_n": 80, "exit_n": 20}` | 10.3% | 0.81 | 14 | 2.1% | 0.36 | 14 |
