# Alpaca Crypto Paper-Trading Bot

An automated crypto bot that trades a **simulated $100,000 Alpaca paper account**, 24/7, on
**GitHub Actions** — free forever, no credit card, no trial that expires.

It trades **crypto only** (BTC/USD and ETH/USD) because Alpaca crypto trades round the clock,
which is what you want from a bot.

> **It cannot spend real money.** Paper mode is the default, and live trading is blocked unless
> you change a setting *and* add an explicit second flag. Nothing here is financial advice.

---

## Start here: the plan is one index, bought monthly

The research below answers "can I trade my way to income?" honestly, and the
answer is no. What survived every honest test is the benchmark itself, so the
plan is now built around it: **one broad index fund (URTH / MSCI World), bought
once a month, never sold**, tracked in paper by a new `core` lane that cannot
place an order. The trading lanes stay paper-only for a year as the evidence
that would change the answer.

The full plan — strategy, measured case, real-money gate, the SAST checklist and
the "what would make me stop" list — is [`docs/PLAYBOOK.md`](docs/PLAYBOOK.md).
The benchmark measurements are [`research/results/report_index_core.md`](research/results/report_index_core.md),
reproducible with `python research/index_core.py`.

The short version of the evidence: over the exact window the equity lane was
walked forward (2003-05-27 → 2026-11-30, 5 bps per side), the best rule-based
system made **6.32%/yr at Sharpe 0.54** and simply holding SPY made **11.06%/yr
at Sharpe 0.66**. Trading the index lost to owning it.

---

## The honest result first

I tested three genuinely different strategies on real Coinbase price history, with fees and
slippage, on data the strategy never saw while its settings were chosen.

| | Out-of-sample 2023–2026 | Buy & hold BTC, same window |
|---|---|---|
| Yearly return (CAGR) | **+5.48%** | +38.58% |
| Sharpe (return per unit of risk) | **0.68** | 0.93 |
| Worst drawdown | **−9.89%** | −53.08% |
| Win rate | 28.9% | — |
| Trades in those 4 years | 38 | — |
| Months that made money | **32.6%** | — |
| Average month on a $1,000 account | **+$4.85** | — |

**Read that honestly: this bot makes money, but it does not beat simply buying and holding
Bitcoin.** What it does much better is *lose less* — about −10% at worst instead of −53%. It is
a lower-risk way to be in the market, not a money printer. If you want "make me rich", this is
not it, and no bot I could build honestly would be.

Detail, all three strategies and every parameter set: [`research/results/report.md`](research/results/report.md).

---

## Can it pay you income instead? No — and here is the proof

The follow-up question was whether *faster* swing/intraday trading could produce steady income
instead of slow growth. I tested three more strategies on 1-hour and 4-hour bars — pullback-to-EMA
in an uptrend, RSI(2) mean reversion with a trend filter, and range breakout after volatility
compression — with the same costs, 1% risk, ATR stops and time stops.

**All three lose money out of sample. On 1-hour bars all six strategies lose money even with zero
fees.** Nothing was deployed: 0 of 6 cleared the gate (positive in and out of sample, OOS
Sharpe ≥ 0.50, ≥ 30 trades, ≥ 50% of months profitable).

| Out-of-sample, after costs | CAGR | Sharpe | Trades/yr | $/month on $1,000 |
|---|---|---|---|---|
| `pullback_ema` (1h) | **−53.57%** | −6.63 | 529 | −62.71 |
| `rsi2_trend` (1h) | **−26.27%** | −5.81 | 206 | −25.45 |
| `squeeze_breakout` (1h) | **−36.20%** | −3.88 | 251 | −36.98 |
| `trend_ema` (4h) | −0.55% | 0.03 | 81 | +0.72 |
| daily trend (what runs today) | **+5.48%** | 0.68 | 9 | +4.85 |

Trading more often multiplied the cost of a small edge instead of creating income. On 4-hour bars
there is a genuine gross edge — +9.44% a year *before* costs — but it needs costs under 24 bps per
side to keep any of it, and Alpaca's fee plus slippage sits right on that line.

**The honest ceiling:** the deployed strategy averages **R48.51 a month per R10,000**, with a
median month of exactly 0.00%. Paying R1,000 a month on R10,000 needs 213% a year. Nothing here
is within a factor of twenty of that, and the highest-frequency strategies did the worst.

Full numbers, every parameter set and the zero-cost proof: [`research/results/report_income.md`](research/results/report_income.md).

---

## Keeping going: diversified rotation is the closest thing to reliable

After that, I stopped trying to trade *faster* and tried trading *wider*: rank a whole universe
of crypto assets by recent return, hold the strong ones, sit in cash otherwise. This is the first
thing in this project that looks like a real, repeatable edge, and it is the best risk-adjusted
result by a wide margin:

| Strategy (out of sample, after costs) | CAGR | Sharpe | Max DD | Months + |
|---|---|---|---|---|
| 1-hour single-asset trading (best of six) | −3.9% | −1.72 | −15.0% | 15% |
| Daily trend (what runs today) | +5.5% | 0.68 | **−9.9%** | 33% |
| Rotation, 12 assets | +25.5% | 0.68 | −54.0% | 48% |
| Rotation, 28 assets, volatility-targeted + regime filter | **+14.0%** | **0.78** | −21.7% | 41% |

Two honest caveats, both measured rather than guessed:

1. **The universe matters more than the rules.** The same strategy made +25.5% on 12 assets and
   +5.5% on 28. Any single headline number here is partly luck — so I am not quoting a winner.
2. **It is still not income.** Positive in 41% of months, flat in 22%, negative in 37%, median
   month 0.00%. The edge is real but it is paid in lumps: several losing months, then one month
   that makes the year. A Sharpe near 0.8 cannot produce a positive month more than about half
   the time — that is arithmetic, not a flaw to fix.

**Nothing from this study was deployed, and `config.json` still runs the daily trend system.**
The rotation fails the gate I declared before running it (≥ 50% of months profitable) and carries
a −22% to −54% drawdown. Enabling it because it is "the best thing found" is exactly the
reasoning that hurts people.

The useful conclusion: **income scales with capital, not with strategy cleverness.** At 14% a
year, R10,000 pays about R117 a month *on average* with 4-in-10 months negative. R8,000 a month
at that return needs roughly R685,000 of capital.

Full working, universe-sensitivity test and survivorship-bias warning: [`research/results/report_reliability.md`](research/results/report_reliability.md).

---

## Setup (phone only, about 10 minutes)

You need two things: an Alpaca paper account (email only, no card) and a free GitHub account.

### 1. Get your Alpaca paper keys

1. On your phone, open **https://app.alpaca.markets** and sign up with your email. No card.
2. You land in a **Paper** account with **$100,000** simulated cash. Make sure the toggle at the
   top says **Paper** (not Live).
3. On the left menu tap **API Keys** → **Generate New Key**.
4. Copy both values somewhere safe for a minute:
   - **Key ID** (starts with `PK...`)
   - **Secret Key** (shown **once** — copy it now or generate a new one)

That's it from Alpaca. Do not paste these into any file.

### 2. Make the repo

1. Open **https://github.com** in your phone browser → sign up free if needed.
2. Tap **+** (top right) → **New repository**.
3. Name it `crypto-bot`.
4. Choose **Public** — this matters. Public repos get **unlimited free** Actions minutes;
   a private repo's free 2,000 minutes/month is not enough for a run every 10 minutes.
5. Tap **Create repository**.

### 3. Put the code in

**a. Upload the three files.** In the new repo tap **Add file** → **Upload files** → choose
`bot.py`, `config.json`, `requirements.txt` from your phone's Files app → **Commit changes**.

**b. Add the schedule file.** Tap **Add file** → **Create new file**. In the filename box type
exactly:

```
.github/workflows/bot.yml
```

(tapping `/` creates the folders for you). Paste the whole contents of this repo's
`.github/workflows/bot.yml` into the big text box, then **Commit changes**.

### 4. Add your keys as secrets

1. In the repo: **Settings** (gear) → **Secrets and variables** → **Actions**.
2. Tap **New repository secret**.
   - Name: `ALPACA_API_KEY_ID` — Value: your Key ID → **Add secret**
3. Tap **New repository secret** again.
   - Name: `ALPACA_API_SECRET_KEY` — Value: your Secret Key → **Add secret**

Names must match exactly (all capitals, underscores). The bot reads them from the environment;
they are never written into the code.

### 5. Switch it on

The schedule is already on: the workflow runs **every 10 minutes** at minutes 7, 17, 27, 37, 47
and 57 (deliberately not on the hour, when GitHub's queue is busiest).

To test it right now:

1. Tap the **Actions** tab → **crypto-paper-bot** (left side) → **Run workflow** → **Run workflow**.
2. Wait ~1 minute, tap the run, tap the **trade** job, expand **Run one bot cycle**.
3. You should see lines like:

```
mode=paper equity=$100,000.00 open_positions=0
BTC/USD: last closed 1Day bar 2026-12-05 00:00Z close=43,023.47 ... want_long=0 bar_age=9.3h
  FLAT BTC/USD: no entry signal
cycle complete
```

That is a normal run. Most runs do nothing — the strategy is deliberately patient and only
enters a few times a month.

If the run is red, open it and read the last line. `Missing Alpaca credentials` means step 4
didn't save. `Refusing to run live` means something set `BOT_MODE=live`; that guard is working.

### 6. Watch it work

- **Every decision** is in the run log (Actions → the run → `Run one bot cycle`) and in
  `logs/bot.log` in the repo.
- **What it holds** is in `state/state.json`. The workflow commits that file every run — that is
  how a free, stateless runner remembers things between runs. Don't edit it by hand.

---

## How the strategy works, in plain language

The winner was **trend following on daily bars**:

- **Enter** when the 12-day average price rises above the 26-day average **and** price is above
  its 200-day average. In words: *the recent trend has turned up and we are in a longer uptrend.*
- **Stay in** until the trend turns back down (12-day average falls below the 26-day).
- **Get out immediately** if price falls more than **2.5× the average daily range** below your
  entry price.
- **Size the position** so that if the stop is hit, you lose exactly **1% of the account**.

Boring on purpose. It does not predict anything; it just follows a big trend up and steps aside
when the trend breaks. That is why it wins only about 3 trades in 10 — it loses small many times
and makes it back on a few long rides.

**Why daily bars and not 4-hour or 1-hour bars?** I tested all three. At 4 hours the trend and
breakout variants were flat to negative out of sample (−0.55% and −0.51% a year) because fees of
0.25% **per side** — 0.5% round trip — plus intraday noise ate the edge. At 1 hour every strategy
lost money even at zero cost. Daily bars trade far less often, so costs stop dominating. That is
the whole reason, and it is measured, not assumed.

**Why cash, not shorts?** Alpaca crypto is spot: you can own it, not borrow and sell it. A
strategy that only works on falling prices would be untradeable here.

---

## The safety rails

1. **Paper by default.** `config.json` says `"mode": "paper"`. Live needs `BOT_MODE=live` **and**
   `ALLOW_LIVE=true`; anything else refuses to trade at all.
2. **Never double-orders.** The state file records the exact bar each signal came from *before*
   the order is sent. A repeated, late, or manually re-run cycle sees "already processed" and does
   nothing. It also reconciles against Alpaca's real positions every run.
3. **Daily kill switch.** If the account is down 3% on the UTC day, no new entries for the rest of
   that day. Exits still work — it never traps you in a position.
4. **Overlap lock.** A file lock plus GitHub's `concurrency` group mean two runs can never trade at
   the same time. A stale lock expires after 25 minutes.

---

## Known weaknesses — read these

1. **It underperforms buy-and-hold.** +5.48%/yr vs +38.58%/yr for just holding BTC over the same
   period. It wins on drawdown, not on return.
2. **It is not income.** The median month is exactly 0.00% because it sits in cash more than half
   the time, and only 1 month in 3 is positive. On R10,000 it averages about R48 a month. Any
   attempt to fix that by trading more often makes it worse — see the income study above.
3. **Small absolute returns.** At 1% risk per trade, a position is only ~11–18% of the account,
   so it is only ~46% invested at any time. To earn more, raise `risk_per_trade_pct` — and accept
   proportionally bigger drawdowns. 2% roughly doubles both.
4. **The stop is software, not a resting order.** Alpaca crypto supports only market, limit and
   stop-limit — no bracket/OCO — so the stop is checked each time the workflow runs. If GitHub is
   late or a wick is violent, the real exit can be worse than the stop. This is the single biggest
   gap between the backtest and reality.
5. **GitHub's scheduler is best-effort.** It can run minutes late, and under heavy load some
   slots are dropped. It is also switched off after 60 days with no repo activity — our state
   commits count as activity, so that solves itself.
6. **Long losing streaks are normal.** 3 wins in 10. 2025 was a small losing year (−2.4%). Do not
   "fix" a drawdown by switching strategy mid-losing-streak; that is how people lose money.
7. **BTC and ETH move together** (correlation ~0.9). This is effectively one bet, not two.
8. **2023–2026 is a short test window.** Four out-of-sample years is decent but not proof. The
   strategy was also selected partly by looking at that window — that is a real bias, and another
   reason to expect future results to be worse than the backtest, not better.
9. **Paper fills are not real fills.** Backtest costs were 0.25% per side, i.e. 0.5% round trip
   (deliberately worse than Alpaca's published fee). Live trading adds behaviour the simulator
   cannot model.
10. **Most things I tried failed, and they are all still in the report.** Mean reversion lost on
    daily bars. Six strategies lost on 1-hour bars, three of them even at zero cost. They are
    reported rather than deleted, because a strategy that only works in a backtest is worse than
    no strategy at all.

---

## Changing things

Everything is in `config.json` (safe to edit in the GitHub web editor):

| Setting | What it does |
|---|---|
| `symbols` | Which pairs to trade, e.g. `["BTC/USD", "ETH/USD", "SOL/USD"]` |
| `risk_per_trade_pct` | % of the account risked per trade. **1.0** now. 2.0 = about double return *and* drawdown |
| `max_open_positions` | How many symbols can be held at once |
| `daily_loss_limit_pct` | Kill-switch threshold |
| `timeframe` | `1Day` (chosen). `4Hour` and `1Hour` were tested and lost money |
| `strategy` | `trend_ema` (chosen) or `donchian_vol`. **Do not use** `pullback_ema`, `rsi2_trend`, `squeeze_breakout` — they are kept only so the research can be re-run, and the bot logs a warning if you select one. The rotation study is research-only and is not wired into the live bot |
| `core` | The plan lane: `ticker`, `monthly_usd`, `cost_bps`, `max_price_age_days`. Paper ledger only |

### To go live later (do not do this until paper has run for a few months)

1. Open a real Alpaca account and fund it. **This is the only step that costs money.**
2. Generate Live API keys (they start with `AK...`).
3. Replace the two repo secrets with the live keys.
4. In `config.json` set `"mode": "live"`, and add a repository **variable**
   `ALLOW_LIVE` = `true` (Settings → Secrets and variables → Actions → **Variables**).
5. Lower `risk_per_trade_pct` to `0.5` while you learn how it behaves with real money.

Nothing else changes — same code, same strategy. That is what "without a rewrite" means here.
Everything above still has no card and no paid tier attached to it.

---

## Why GitHub Actions and not Cloudflare Workers

Cloudflare's free cron can't run this: Workers on the free plan don't run Python with numpy/pandas,
can't persist a state file between runs without adding D1/KV, and a 10-minute cadence on a
Python Worker is not a supported path. GitHub Actions runs the real Python, on a real filesystem,
for free and unlimited on a public repo, with no card on file — and the state file can simply be
committed back. The trade-off is the scheduler's imprecision, listed above.

---

## Files

| File | Purpose |
|---|---|
| `bot.py` | Everything the bot does: data, indicators, strategies, sizing, orders, state, backtest |
| `core_lane.py` | The plan: one index bought monthly, paper ledger, no broker client, no sell path |
| `config.json` | Your settings. No secrets in here, ever |
| `requirements.txt` | Pinned dependencies |
| `.github/workflows/bot.yml` | The 10-minute schedule and the state commit |
| `.github/workflows/core.yml` | The daily 05:00 UTC plan lane |
| `.github/workflows/research.yml` | Manual: re-run the backtests |
| `research/run_research.py` | The backtest experiment (in-sample selection, out-of-sample report) |
| `research/fetch_data.py` | Downloads the price history once |
| `research/index_core.py` | The benchmark study behind the plan |
| `research/results/report.md` | Daily study: full results, all strategies, all parameter sets |
| `research/results/report_income.md` | Income study: 1h/4h results, monthly income view, zero-cost proof |
| `research/cost_sensitivity.py` | Is it failing on fees, or does it have no edge? |
| `research/results/report_reliability.md` | Rotation study: the best edge found, and why it still is not income |
| `research/results/report_index_core.md` | The benchmark, measured: decades, monthly buying, cost of timing |
| `research/fetch_universe.py` | Download daily bars for the crypto universe |
| `research/rotation.py` | Cross-sectional momentum rotation backtest |
| `research/rotation_variants.py` | Volatility targeting and regime filter on top of it |
| `docs/PLAYBOOK.md` | The plan on a phone: strategy, gate, schedule, stop list |
| `docs/NOTES.md` | Your weekly discipline log |
| `state/state.json` | Created on first run. The bot's memory |
| `state/core_ledger.json` | The plan lane's paper ledger |
| `logs/bot.log` | Every decision, newest last |

You can run the backtest yourself any time: **Actions → strategy-research → Run workflow**.

---

## Three lanes: two paper trading systems and the plan

`config.json` has a `systems` list for the trading lanes. Both read the same live
prices every 10 minutes and each keeps its own equity curve in `paper/`, which
the workflow commits back. The `core` lane is separate on purpose — its own
daily job (`.github/workflows/core.yml`, 05:00 UTC / 07:00 SAST), no Alpaca keys,
and a paper ledger in `state/core_ledger.json`:

| Lane | What it does | Sends orders? |
|---|---|---|
| `trend_ema` | the original single-asset 200-day trend system | yes, to Alpaca paper |
| `rotation` | ranks 20 coins, holds the top 10 above their 200-day average, volatility-targeted to 20%, all cash while BTC is under its 200-day average | **no** — shadow ledger only |
| `core` | buys one index ETF (URTH) once a month, marks it to market, never sells — **the plan** | **no** — paper ledger only (`core_lane.py`) |

The rotation is a shadow book on purpose. Two strategies sharing one Alpaca
account would fight over the same buying power and each would corrupt the
other's positions. Shadow keeps the comparison honest and cannot place a wrong
order. Costs (25 bps per side) are still charged on its turnover.

`paper/core.txt` is the one line that matters — the plan, on a phone:

```
2026-12-07 | CORE 1x $250 in -0.1% | URTH 1.260 units | paper | next buy next month
```

`paper/summary.txt` is the research line (the two paper trading lanes):

```
2026-12-06 | ROT +1.10% MTD DD -4.2% 42% months+ | TREND +0.42% MTD DD -1.8% 33% months+ | paper
```

## Survivorship bias: re-tested with dead coins

The earlier rotation numbers used only coins that still exist. Five collapsed
pairs were fetched from Binance's free archive (`data.binance.vision` keeps
delisted files) and each was verified as a >95% collapse from its own all-time
high: **LUNA, FTT, SRM, MITH, PERL**. LUNA is cut at the token swap so the
replacement chain's rebound is not credited to holders of the old token.

| Variant | Survivors only | With dead coins | Gap |
|---|---|---|---|
| top 10, vol-targeted, regime filter | 14.00% | **12.87%** | **−1.13 pts** |
| plain top 5 | 5.50% | 0.92% | −4.58 pts |

The diversified, risk-managed version keeps most of its edge; the concentrated
version was mostly survivorship. Full write-up:
[`research/results/report_honest_universe.md`](research/results/report_honest_universe.md).
