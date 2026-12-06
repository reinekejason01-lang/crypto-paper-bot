# "Keep trying until something is reliable" — what happened

I tried four more structurally different approaches after the income study failed. One of them
found a **genuine, repeatable positive edge** — the first thing in this whole project that looks
like a real premium. It still does not produce **reliable monthly income**, and I can now show
exactly why, with numbers, instead of just asserting it.

**Short version:** the best structure found is a diversified momentum rotation with volatility
targeting and a market regime filter — about **14% a year with a 22% worst drawdown and a
Sharpe of 0.78**. That is roughly three times the risk-adjusted quality of the trend system
currently deployed. But it is positive in only **4 months out of 10**, and the median month is
**0.00%**. Expectancy is reliable over years; *income* is not.

---

## What was tried, in order

| # | Idea | Result out of sample |
|---|---|---|
| 1 | Faster trading of the same signals (1h, 4h) | Loses money; on 1h bars loses **even at zero fees** |
| 2 | Maker vs taker execution | Alpaca charges 0.15% maker / 0.25% taker — real, but 15 bps still kills high turnover |
| 3 | **Cross-sectional rotation, 12 assets** | **+25.5% a year**, Sharpe 0.68, but **−54% drawdown** |
| 4 | Same rotation on **28 assets** | **+5.5% a year**, Sharpe 0.41, **−75% drawdown** |
| 5 | + volatility targeting + regime filter | **+14% a year**, Sharpe **0.78**, **−22% drawdown** |

The jump from #3 to #4 is the most important line in this table and it is bad news: **the same
strategy, run on a wider universe of equally-surviving assets, lost four fifths of its return.**
That means the 12-asset number was substantially luck of the draw. Anyone reporting #3 alone
would have been overfitting to a universe, which is a subtler version of overfitting to
parameters.

---

## The rotation strategy

Rank a universe of crypto assets by their trailing 30-day return each week. Hold the top K —
but only those still above their own 200-day average. Equal weight, rest in cash. Rebalance at
the next day's open, 25 bps per side on turnover.

Why this is structurally different from everything tested before: it trades a handful of times a
month rather than hundreds of times a day, so the 0.25% taker fee stops being fatal, and it holds
many assets instead of one, so a single bad call cannot sink it.

### 12-asset universe, all 8 parameter sets (out of sample)

| top K | lookback | rebalance | IS CAGR | IS Sharpe | OOS CAGR | OOS Sharpe | OOS DD | OOS months + |
|---|---|---|---|---|---|---|---|---|
| 3 | 30d | 7d | 102.5% | 1.27 | **+32.5%** | 0.77 | −51.8% | 46% |
| 3 | 90d | 7d | 101.2% | 1.25 | +25.8% | 0.68 | −56.0% | 48% |
| 5 | 30d | 7d | 116.6% | 1.35 | +25.5% | 0.68 | −54.0% | 48% |
| 5 | 90d | 7d | 111.3% | 1.32 | +21.3% | 0.62 | −56.9% | 48% |
| 3 | 30d | 30d | 104.7% | 1.29 | +13.1% | 0.50 | −48.9% | 48% |
| 3 | 90d | 30d | 103.7% | 1.30 | +22.4% | 0.64 | −62.5% | 50% |
| 5 | 30d | 30d | 107.9% | 1.32 | −0.2% | 0.26 | −63.3% | 48% |
| 5 | 90d | 30d | 102.7% | 1.28 | +4.6% | 0.36 | −64.5% | 46% |

Every set is positive in-sample, most are strongly positive out of sample, and the Sharpe
barely moves across settings — that is what a real edge looks like, as opposed to the
single-asset grid where neighbouring settings disagreed wildly. **But the drawdowns are 50–65%.**

### Then the universe doubled — and the edge shrank

Same rules, same parameters, 28 assets instead of 12:

| Variant | OOS CAGR | Sharpe | Max DD | Months + | Flat months | Negative months | $/mo on $1,000 |
|---|---|---|---|---|---|---|---|
| base (top 5) | +5.50% | 0.41 | −75.3% | 50.0% | 2.2% | 47.8% | +33.37 |
| + regime filter | +10.28% | 0.46 | −58.9% | 34.8% | 21.7% | 43.5% | +35.69 |
| + vol target 20% | +8.67% | 0.51 | −26.9% | 50.0% | 2.2% | 47.8% | +9.19 |
| + regime + vol 20% | +7.69% | 0.50 | −20.6% | 41.3% | 21.7% | 37.0% | +8.32 |
| broad (top 10) | +13.18% | 0.51 | −73.6% | 50.0% | 2.2% | 47.8% | +38.72 |
| **broad + vol 20%** | **+14.74%** | **0.74** | −27.8% | 50.0% | 2.2% | 47.8% | +14.64 |
| **broad + regime + vol 20%** | +14.00% | **0.78** | **−21.7%** | 41.3% | 21.7% | 37.0% | +13.99 |

`vol_target` scales gross exposure down when the basket's 30-day volatility is running hot.
`regime` holds all cash while BTC is below its 200-day average.

Two things fall out of this table:

1. **Risk management works.** Volatility targeting cut the drawdown from −75% to −28% and
   *raised* the Sharpe from 0.41 to 0.74. The regime filter cut it further to −22%. This is the
   closest thing to "reliable" found in the entire project: Sharpe 0.78, about 14% a year, and
   the worst peak-to-trough loss is 22% instead of 75%.
2. **It still isn't income.** The best risk-adjusted variant is positive in **41% of months**,
   flat in 22%, negative in 37%. The median month is **0.00%**.

---

## Why a Sharpe of 0.78 cannot be "steady income"

A Sharpe of 0.78 a year is a monthly Sharpe of about 0.22. Even in a well-behaved distribution
that puts the chance of a positive month near 59%; crypto's fat tails and a few explosive months
carrying the whole year pull the observed hit rate down to the 40–50% you see above. The
expectancy is real, but it is **paid in lumps**: several losing months, then one month that makes
the year.

That is not a flaw in the strategy. It is what a genuine risk premium looks like at these
volatilities. Anybody selling "consistent monthly income" from crypto trading is either
describing something with far more capital behind it, or a backtest that does not survive.

**Income scales with capital, not with cleverness.** 14% a year on R10,000 is R117 a month
*average*, with 4-in-10 months negative. To get R8,000 a month at that return you need roughly
R685,000 of capital. No amount of strategy work substitutes for that.

---

## What I did about it

**Nothing was deployed, and `config.json` is unchanged.** The rotation strategy fails the
pre-declared gate on one clause — at least 50% of months profitable — and it carries a −22% to
−54% drawdown depending on variant. Enabling it because it is "the best thing found" would be
exactly the reasoning that gets people hurt, and it would contradict the rule I set before
running anything.

The research is committed so it can be re-run, and so the next person does not have to trust me.

---

## The honest ranking of everything tested

| Structure | OOS CAGR | Sharpe | Max DD | Months + | Verdict |
|---|---|---|---|---|---|
| 1h/4h single-asset trading | −54% to +2% | negative | −95% | 0–26% | **dead** — loses at zero cost on 1h |
| Daily single-asset trend (deployed) | +5.5% | 0.68 | −10% | 33% | survives; low drawdown, tiny return |
| Rotation, 12 assets | +25.5% | 0.68 | −54% | 48% | universe-lucky, not deployable |
| **Rotation, 28 assets, vol-targeted + regime** | **+14.0%** | **0.78** | **−22%** | 41% | **best available; growth, not income** |

---

## Threats to validity (specific to the rotation work)

1. **Survivorship bias — the big one.** Every asset in the universe is still listed today. Coins
   that went to zero (LUNA, FTT, and others) are absent, so the rotation never had the chance to
   buy them. This inflates every number here and cannot be fixed with data from this venue.
2. **Universe sensitivity.** Demonstrated above: 12 → 28 assets roughly halved the return. Any
   single headline number is not trustworthy.
3. **Short out-of-sample window.** Four years, dominated by two bull phases.
4. **Many trials.** Across this project I have now run roughly 60 configurations on one market.
   Some positive result is guaranteed. The rotation family is the most convincing because
   *neighbouring settings agree*, but that is evidence, not proof.
5. **Correlation in a crash.** In a liquidation event, crypto correlations go to 1 and 10
   positions behave like one. The −22% drawdown is a backtest figure; live it can gap.

---

## If you want to keep going, the honest next steps

- **Paper-trade the vol-targeted rotation for 3 months** next to the deployed trend system and
  compare monthly hit rates with real fills. That is measurement, not more backtesting.
- **Get a proper universe with dead coins** (a delisted-symbol dataset) to kill the survivorship
  bias before trusting the return figures.
- **Accept the shape of the answer:** ~14% a year with quarter-size drawdowns is a good outcome
  for a free, automated, long-only crypto strategy. Treat it as compounding capital. If you need
  monthly cash flow, it has to come from a larger base or from outside crypto.

---

## Reproduce

```bash
pip install -r requirements.txt
python research/fetch_universe.py        # 12-asset universe, daily bars
python research/rotation.py              # grid, IS selection, OOS report
python research/rotation_variants.py     # vol targeting + regime filter, 28 assets
```
