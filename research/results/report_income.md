# Income study — did faster trading produce steady income?

**Verdict: no. Not one of the six strategies tested produces dependable income out of sample,
and the three new swing/intraday strategies all lose money.**

The worst part for the "income" idea: on 1-hour bars every strategy loses money **even with zero
fees and zero slippage**. So this is not a case of costs eating a real edge. At that frequency
there is no edge to eat. Trading more often did not create income — it converted a small edge
into a reliable loss.

The controller this robot runs today (daily trend following) remains the only thing in this
project that has survived out of sample, at +5.48% a year. Its income profile is also poor:
a median month of exactly **0.00%**, because it sits in cash more than half the time.

---

## Method, and what is different from the first study

- **Data:** the same cached Coinbase 1-hour candles. 1-hour runs use them raw; 4-hour runs
  aggregate them into 4-hour bars. BTC/USD and ETH/USD from 2017, SOL/USD held out entirely.
- **Fills:** signal at the close of a bar, fill at the **next bar's open**. No lookahead.
- **Costs:** 20 bps fee + 5 bps slippage **per side** = 50 bps round trip. Verified against the
  code: slippage is applied to the fill price, and the fee line charges commission only.
  *(The first version of this backtest charged slippage twice — in the fill price and again in
  the fee — so its numbers were really 60 bps round trip. That is fixed, which is why the
  deployed strategy now reads +5.48% instead of +5.35%.)*
- **Sizing:** 1% of equity risked per trade, 2.5× ATR stop (3.0× for mean reversion), max 25%
  notional per position, 2 positions, long only, no leverage.
- **Time stops:** every new strategy exits on a clock as well as on price, so "frequent trades"
  cannot be achieved purely by holding forever.

### The deployment gate, declared before the run

A strategy is only deployed if **all** of these hold out of sample:

1. positive in-sample CAGR (it works on the data it was chosen on),
2. positive out-of-sample CAGR,
3. OOS Sharpe ≥ 0.50,
4. at least 30 OOS trades,
5. at least 50% of OOS months profitable.

Anything that merely looks good in-sample is reported and **not** deployed.

---

## The three new strategies

**1. `pullback_ema` — buy the dip inside an uptrend.** Price above its 200-EMA and the 21-EMA
above the 55-EMA; buy when price dips to the 21-EMA and closes back above it; exit on a close
back below the 21-EMA or the time stop. The classic swing setup.

**2. `rsi2_trend` — RSI(2) mean reversion with a trend filter.** Buy when 2-period RSI is below
5/10/15 *and* price is above its 200-EMA; exit when RSI recovers above 60–65 or on a 6–12 bar
time stop. The classic short-term "income" trade.

**3. `squeeze_breakout` — range breakout after volatility compression.** When Bollinger width is
in the bottom 30–50% of its last 100 bars, buy a close above the prior 20-bar high. Exit on the
prior 10-bar low or a 48-bar time stop.

---

## Out-of-sample results: 1-hour bars (2023–2026, after costs)

| Strategy | IS CAGR | CAGR | Sharpe | Max DD | Win% | Trades/yr | Avg hold | Months + | Worst streak | Avg month | $/mo on $1,000 | R/mo on R10,000 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| trend_ema `30/80` | +9.66% | **−31.64%** | −2.12 | −81.08% | 11.5% | 271 | 28h | 17.4% | 64 | −3.00% | −30.04 | −300.36 |
| range_mr `z2.0/72` | −6.00% | **−3.91%** | −1.72 | −15.03% | 33.8% | 20 | 8h | 15.2% | 8 | −0.34% | −3.36 | −33.61 |
| donchian_vol `30/20` | −3.97% | **−29.31%** | −2.49 | −76.25% | 18.2% | 180 | 25h | 15.2% | 37 | −2.82% | −28.24 | −282.36 |
| pullback_ema `34/89` | −38.81% | **−53.57%** | −6.63 | −95.24% | 13.7% | 529 | 7h | 0.0% | 51 | −6.27% | −62.71 | −627.06 |
| rsi2_trend `rsi5` | −26.93% | **−26.27%** | −5.81 | −69.75% | 25.2% | 206 | 3h | 0.0% | 23 | −2.55% | −25.45 | −254.49 |
| squeeze_breakout `20/10/30` | −30.17% | **−36.20%** | −3.88 | −84.96% | 18.4% | 251 | 14h | 13.0% | 44 | −3.70% | −36.98 | −369.78 |

Nothing is close. The two "frequent trade" favourites — `pullback_ema` at 529 trades a year and
`rsi2_trend` at 206 — are the worst two, with **zero profitable months out of 46**. A strategy
that never has a good month cannot pay income.

## Out-of-sample results: 4-hour bars (2023–2026, after costs)

| Strategy | IS CAGR | CAGR | Sharpe | Max DD | Win% | Trades/yr | Avg hold | Months + | Worst streak | Avg month | $/mo on $1,000 | R/mo on R10,000 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| trend_ema `12/26` | +28.90% | −0.55% | 0.03 | −22.20% | 18.3% | 81 | 81h | 37.0% | 21 | +0.07% | +0.72 | +7.17 |
| range_mr `z2.0/48` | −1.35% | +0.59% | 0.28 | −4.34% | 67.7% | 8 | 33h | 26.1% | 4 | +0.05% | +0.53 | +5.27 |
| donchian_vol `55/20` | +18.71% | −0.51% | 0.01 | −17.00% | 23.4% | 32 | 122h | 32.6% | 12 | +0.02% | +0.24 | +2.37 |
| pullback_ema `21/55` | +15.88% | −15.93% | −1.56 | −49.41% | 18.2% | 142 | 28h | 21.7% | 30 | −1.40% | −14.00 | −139.97 |
| rsi2_trend `rsi5` | −9.43% | −8.37% | −2.05 | −28.97% | 43.1% | 53 | 13h | 28.3% | 8 | −0.73% | −7.33 | −73.32 |
| squeeze_breakout `20/10/30` | +13.80% | −15.59% | −1.27 | −48.55% | 18.2% | 80 | 55h | 26.1% | 26 | −1.29% | −12.88 | −128.80 |

Three are "flat to slightly positive" at under 1% a year — that is noise, not income, and all
three fail the Sharpe and monthly-consistency gates. The two best in-sample fits (trend +28.90%,
squeeze +13.80%) both turned into double-digit losses out of sample. That gap is the whole story
of fast trading on retail costs.

---

## Why it fails: the cost sweep

Each strategy's in-sample-selected parameters, run over the out-of-sample window at several
per-side cost levels. If a strategy only turns positive at zero cost, it has no tradeable edge.

### 1-hour: no edge even for free

| Strategy | 0 bps | 10 bps | 20 bps | 25 bps | Breakeven |
|---|---|---|---|---|---|
| trend_ema | −3.39% | −15.47% | −26.04% | −30.83% | loses even at 0 |
| range_mr | −1.52% | −2.45% | −3.37% | −3.83% | loses even at 0 |
| donchian_vol | −11.12% | −18.62% | −25.50% | −28.71% | loses even at 0 |
| pullback_ema | −9.25% | −30.18% | −46.28% | −52.89% | loses even at 0 |
| rsi2_trend | −4.27% | −13.52% | −21.88% | −25.76% | loses even at 0 |
| squeeze_breakout | −12.45% | −22.55% | −31.49% | −35.56% | loses even at 0 |

**Every single one is negative at zero cost.** The signals themselves are wrong at that
frequency — buying 1-hour dips in a market that keeps falling, and stopping out.

### 4-hour: a real but tiny gross edge, smaller than the cost to harvest it

| Strategy | 0 bps | 10 bps | 20 bps | 25 bps | Breakeven |
|---|---|---|---|---|---|
| trend_ema | +9.44% | +5.35% | +1.40% | −0.51% | 23.7 bps/side |
| range_mr | +1.66% | +1.34% | +1.02% | +0.86% | still positive |
| donchian_vol | +4.06% | +2.56% | +1.08% | +0.35% | still positive |
| pullback_ema | +0.21% | −6.47% | −12.71% | −15.67% | 0.3 bps/side |
| rsi2_trend | −2.55% | −4.90% | −7.20% | −8.32% | loses even at 0 |
| squeeze_breakout | −6.37% | −9.93% | −13.35% | −15.02% | loses even at 0 |

At 4 hours there *is* a gross edge (trend +9.4% a year before costs), but it needs costs under
about 24 bps **per side** to keep any of it. Alpaca's crypto taker fee plus realistic slippage
puts that at or above 25 bps, so the edge is gone at exactly the cost you would actually pay.
The survivors at 25 bps (+0.35%, +0.86%) are inside the noise, with only a quarter of months
profitable.

---

## What "income" would actually require

The best out-of-sample result anywhere in this project is the already-deployed daily trend
system at **+5.48% a year**. On a R10,000 account that is:

**R48.51 a month on average** (R597.88 a year), with a **median month of exactly 0.00%** and
only **1 month in 3** finishing positive.

To pay **R1,000 a month on R10,000** you would need **10% a month**, i.e. **213% a year**
compounded. Nothing here gets within a factor of twenty, and the strategies that traded most
often did the worst. At R100,000 of capital the same 5.48% pays about R485 a month — still not
"income" in any normal sense, and that is the honest ceiling of what this approach can do.

Faster trading does not fix a small edge. It multiplies the cost of one.

---

## What this does not prove

- It does not prove no intraday crypto strategy can work. It proves **these six**, on **this
  venue and these costs**, with **long-only spot**, do not. Shorting, funding-rate carry, or
  maker-only execution at 0–5 bps would be different experiments.
- The OOS window is four years of mostly rising prices; a different regime could favour
  mean reversion. That possibility is not a reason to deploy a strategy that lost.
- One selection bias remains: parameters were chosen in-sample, but the choice of *which three
  ideas to test* was mine.

---

## Reproduce

```bash
pip install -r requirements.txt
python research/fetch_data.py                        # once, ~4 min
python research/run_research.py --tf 1Hour
python research/run_research.py --tf 4Hour
python research/cost_sensitivity.py                  # the zero-cost proof
```

Raw numbers, including every trade and every equity point: `results_1hour.json`,
`results_4hour.json`, `cost_sensitivity.json`.
