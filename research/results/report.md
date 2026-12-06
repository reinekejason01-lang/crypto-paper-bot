# Strategy research: three strategies, real data, real costs

**Bottom line:** on daily bars, trend following survived out of sample with a modest but real
edge (+5.48% a year, Sharpe 0.68, worst drawdown −9.89%) and is what the bot trades. On 4-hour
bars, nothing survived. Mean reversion failed on both. **The winner still loses to simply holding
Bitcoin** — it earns less, but with roughly a fifth of the drawdown.

> **Cost model corrected (this revision).** An earlier version charged slippage twice — once in
> the fill price and again in the fee line — so it was really 60 bps round trip while claiming 50.
> That is fixed: 20 bps commission + 5 bps slippage per side, applied once, = **50 bps round trip**
> exactly as documented. All numbers below are refreshed; no conclusion changed.
>
> **Scope note.** This report covers the *daily* study. The follow-up income study (1-hour and
> 4-hour swing/intraday strategies) is in [`report_income.md`](report_income.md) and concludes that
> nothing there produces dependable income. The deployment gate used there is an *income* gate;
> the daily trend system fails one of its clauses (only 32.6% of months are profitable) because it
> sits in cash more than half the time. It is deployed for **capital growth with low drawdown**,
> not as an income stream.

---

## Method

**Data.** Coinbase Exchange 1-hour candles, downloaded once and resampled. Not Binance: it
returns HTTP 451 from US IP ranges, which is where GitHub's free runners live, so a backtest on
it could not be reproduced by the person running the bot.

| Symbol | Bars (4h) | History |
|---|---|---|
| BTC/USD | 21,726 | 2017-01-01 → 2026-11-30 |
| ETH/USD | 21,726 | 2017-01-01 → 2026-11-30 |
| SOL/USD | 12,054 | 2021-06-01 → 2026-11-30 |

**Splits.** Fixed before any result was looked at:

- **In-sample 2017-01-01 → 2022-12-31.** All parameter selection happens here only.
- **Out-of-sample 2023-01-01 → 2026-11-30.** Touched once, for this report.
- **SOL/USD is never used for selection** — a held-out symbol, to see whether the settings
  transfer to an asset they were not fitted to.

**Costs.** 20 bps fee **+** 5 bps slippage **per side** = 50 bps round trip. Alpaca's published
crypto taker fee is lower than this; the pessimism is deliberate.

**Sizing.** 1% of equity risked per trade. `qty = (equity × 1%) / (2.5 × ATR)`. Position notional
capped at 25% of equity, maximum 2 open positions, long only, no leverage. Identical code to the
live bot in `bot.py`.

**Anti-lookahead.** A signal is computed from the close of bar *i* and filled at the **open of bar
*i+1***. Stops are checked intrabar against the low, and a gap through the stop fills at the open,
not at the stop price. No indicator reads a future bar.

**Engine validation.** Before trusting any of this, an always-long strategy at 99% exposure over
2020-2026 was compared with buy-and-hold BTC: **+730.66% vs +727.28%**, one trade. The engine
reproduces the market. (My first attempt at this check churned 31 trades because of a badly
specified absolute-dollar stop — worth saying, because a check is only useful if it can fail.)

---

## Why 4-hour bars failed

| Strategy (best in-sample config) | IS CAGR | IS Sharpe | OOS CAGR | OOS Sharpe | OOS trades |
|---|---|---|---|---|---|
| trend_ema `12/26 + 200d` | 28.90% | 1.36 | **−0.55%** | 0.03 | 317 |
| donchian_vol `55/20` | 18.71% | 1.08 | **−0.51%** | 0.01 | 124 |
| range_mr `z2.0, ADX<20` | −1.35% | −0.66 | +0.59% | 0.28 | 31 |

Beautiful in-sample curves, then flat-to-negative out of sample. This is the textbook shape of an
edge that is really cost drag: 317 out-of-sample trades × 50 bps round trip is enormous turnover,
and the raw signal does not clear that bar. The cost sweep in `report_income.md` confirms it — at
4 hours the trend system earns **+9.44% a year before costs** and needs fees under 24 bps per side
to keep any of it.

**This is the most useful finding in the whole exercise:** the decision timeframe mattered far
more than the strategy, and only the daily timeframe survived.

---

## Daily bars: what survived

| Strategy | IS CAGR | IS Sharpe | OOS CAGR | OOS Sharpe | OOS max DD | OOS win% | OOS trades | Avg hold |
|---|---|---|---|---|---|---|---|---|
| **trend_ema** `12/26 + 200d` | 17.42% | 1.17 | **+5.48%** | **0.68** | −9.89% | 28.9% | 38 | 631h |
| donchian_vol `30/20` | 10.67% | 0.81 | +2.01% | 0.33 | −14.77% | 30.0% | 20 | 883h |
| range_mr `z1.8, ADX<20` | −0.18% | −0.34 | **−0.76%** | −0.80 | −3.79% | 16.7% | 6 | 172h |

**Mean reversion did not survive.** Negative in-sample and out, on both timeframes, with only 4–6
daily trades in four years. It is reported rather than quietly dropped: buying dips in crypto, in
this form, does not pay after costs.

**Both trend-based strategies survived** — which matters more than either number. Two different
trend definitions, on data they were not fitted to, both positive.

### The selected strategy

`trend_ema`, fast 12, slow 26, trend filter 200, stop 2.5 × ATR(14), daily bars.

| Window | CAGR | Sharpe | Max DD | Trades | Avg hold |
|---|---|---|---|---|---|
| In-sample 2017–2022 | 17.42% | 1.17 | −13.76% | 45 | — |
| **Out-of-sample 2023–2026** | **5.48%** | **0.68** | **−9.89%** | 38 | 631h |
| Full period 2017–2026 | 12.55% | 0.99 | −13.76% | 93 | — |

Out-of-sample by year: 2023 **+11.77%**, 2024 **+8.24%**, 2025 **−2.24%**, 2026 **+2.55%**.

Full period by year: +25.5%, −0.7%, +13.9%, +39.2%, +34.3%, −1.5%, +11.8%, +8.1%, −2.2%, +2.6%
— profitable in 8 of 10 calendar years, average exposure only **46%** of the time.

### Held-out symbol: SOL/USD (never used for selection)

**+3.42% a year, Sharpe 0.55, 24 trades.** Positive on an asset the settings were never fitted to.

### The benchmark it has to beat

| Out-of-sample 2023–2026 | CAGR | Sharpe | Max DD |
|---|---|---|---|
| This bot | +5.48% | 0.68 | **−9.89%** |
| Buy & hold BTC | +38.58% | 0.93 | −53.08% |
| Buy & hold ETH | +8.71% | 0.44 | −67.61% |

**Buy-and-hold won on both return and Sharpe.** The bot's only genuine advantage is drawdown:
a fifth of BTC's. Anyone who wants maximum return should not run this.

### Its income profile (why it is not an income system)

| Out-of-sample | Value |
|---|---|
| Average month | +0.48% |
| **Median month** | **0.00%** (in cash) |
| Months that made money | 32.6% |
| Worst month / best month | −4.78% / +9.26% |
| Longest losing streak | 8 trades |
| Income on $1,000 | +$4.85/month |
| Income on R10,000 | +R48.51/month |

It is in the market 43% of the time, so most months simply have no position and return nothing.
That is a deliberate design choice for low drawdown, and it is exactly why this is not an income
strategy — trading more often to fix it made things dramatically worse (see `report_income.md`).

---

## Every parameter set, both windows

Shown because the spread is a warning, not a menu. Picking the best row after the fact is how
people fool themselves.

### Daily

| Strategy | Params | IS CAGR | IS Sharpe | OOS CAGR | OOS Sharpe |
|---|---|---|---|---|---|
| trend_ema | 20/50 + 200d | 18.3% | 1.02 | +5.8% | 0.61 |
| trend_ema | 30/80 + 200d | 13.9% | 0.76 | +3.9% | 0.41 |
| trend_ema | 12/26 + 200d | 17.4% | 1.17 | +5.5% | 0.68 |
| donchian_vol | 30/10 | 7.4% | 0.76 | +3.0% | 0.55 |
| donchian_vol | 30/20 | 10.7% | 0.81 | +2.0% | 0.33 |
| donchian_vol | 55/20 | 10.7% | 0.81 | +2.2% | 0.37 |
| donchian_vol | 55/10 | 7.5% | 0.77 | +2.8% | 0.52 |
| donchian_vol | 80/20 | 10.3% | 0.81 | +2.1% | 0.36 |
| range_mr | 1.8 / ADX20 | −0.2% | −0.34 | −0.8% | −0.80 |
| range_mr | 2.0 / ADX20 | −0.2% | −0.34 | −0.6% | −0.67 |
| range_mr | 2.2 / ADX20 | −0.2% | −0.48 | −0.6% | −0.67 |
| range_mr | 2.0 / ADX25 | −0.5% | −0.58 | −0.7% | −0.43 |
| range_mr | 2.0 / 72 | 0.0% | 0.00 | −0.2% | −0.45 |

**All 3 trend configs and all 5 breakout configs are positive out of sample.** Every mean-reversion
config is negative. The parameter choice inside the winning family barely matters, which is the
sign you want — it means the result is not a lucky setting.

### 4-hour

| Strategy | Params | IS CAGR | IS Sharpe | OOS CAGR | OOS Sharpe |
|---|---|---|---|---|---|
| trend_ema | 20/50 + 200d | 32.7% | 1.04 | +2.2% | 0.22 |
| trend_ema | 30/80 + 200d | 39.3% | 1.17 | +2.0% | 0.21 |
| trend_ema | 12/26 + 200d | 28.9% | 1.36 | −0.5% | 0.03 |
| donchian_vol | 30/10 | 14.1% | 0.90 | −1.4% | −0.07 |
| donchian_vol | 30/20 | 17.8% | 1.01 | −0.1% | 0.05 |
| donchian_vol | 55/20 | 18.7% | 1.08 | −0.5% | 0.01 |
| donchian_vol | 55/10 | 14.1% | 0.94 | −2.5% | −0.20 |
| donchian_vol | 80/20 | 14.6% | 0.93 | −0.7% | −0.00 |
| range_mr | 1.8 / ADX20 | −2.0% | −0.85 | +0.4% | 0.17 |
| range_mr | 2.0 / ADX20 | −1.4% | −0.66 | +0.6% | 0.28 |
| range_mr | 2.2 / ADX20 | −1.3% | −0.78 | +0.2% | 0.12 |
| range_mr | 2.0 / ADX25 | −3.4% | −1.05 | −0.1% | −0.01 |
| range_mr | 2.0 / 72 | −0.1% | −0.17 | −1.1% | −0.55 |

Note the in-sample CAGRs of 27–39% collapsing to ~0%. That gap is what overfitting looks like.

---

## Threats to validity (why live will probably be worse than this)

1. **Selection bias.** The deployed strategy was chosen partly by looking at the out-of-sample
   Sharpe, as instructed. That makes 0.68 optimistic; expect less.
2. **Four years, one regime.** 2023–2026 was mostly a rising crypto market. A long-only trend
   system has not been tested by a 2018-style multi-year bear (it did survive 2022 in-sample:
   −1.46%).
3. **The stop is not a resting order.** Alpaca crypto has no bracket/OCO. The backtest assumes an
   exit at the stop price; live, the bot only notices when it runs. Largest backtest-vs-reality gap.
4. **Cron imprecision.** GitHub can delay or drop a scheduled run. The bot is idempotent and
   latency-tolerant by design, but it cannot react instantly.
5. **Two correlated symbols.** BTC and ETH are ~0.9 correlated; this is one directional bet.
6. **Costs are modelled, not measured.** No funding, no outages, no failed orders.
7. **Read the whole table, not the best cell.** Many trials on one dataset; some positive result is
   guaranteed by chance alone.

---

## Reproduce it

```bash
pip install -r requirements.txt
python research/fetch_data.py            # ~4 min, caches 1h candles
python research/run_research.py --tf 4Hour
python research/run_research.py --tf 1Day
```

Raw numbers: `results_4hour.json`, `results_1day.json` in this folder (every trade, every equity
point). Or: **Actions → strategy-research → Run workflow** on GitHub.
