# The plan: one index, bought monthly, plus a year of proof before any rand moves

Written for a phone. Plain words. Every number here comes from a file in this repo
and names that file. Nothing here is a prediction.

Read this once properly, then only ever read the checklist at the bottom.

---

## 1. The blunt verdict

**Do not day trade. Do not swing trade. Own one broad index and add to it once a
month, automatically.**

I tested the alternative properly before saying that — over 200 configurations
across crypto, US indices and sector ETFs, with fees, on data the settings never
saw. The fastest trading lost the most money. The best rule-based system I found
still lost to simply holding the index it was trading:

| Same 23.5 years, same costs | A year | Per unit of risk | Worst fall |
|---|---|---|---|
| Best rule-based system found (equity rotation) | **6.32%** | 0.54 | −29.5% |
| Just holding SPY (S&P 500) | **11.06%** | 0.66 | −55.2% |

Source: `research/results/report_equity_lane.md`, walk-forward section. That
report is the honest one: it re-picks the system every 3 years using only the
previous 3 years, then trades the next 3, and stitches the curve. No fold ever
sees its own trading window. My `research/index_core.py` recomputes the SPY row
from the same cached data and gets 11.06% again.

So the honest answer to "which strategy?" is: **the one with no decisions in it.**
The bot keeps running in paper, because a year of forward evidence is how you
find out whether I am wrong — and it cannot cost you anything to find out.

---

## 2. The strategy, in plain words

**What it holds:** one fund that owns roughly 1,500 large companies across 23
developed countries. In this repo it is measured as **URTH** (iShares MSCI
World). If your platform only offers an S&P 500 fund, use that instead — same
rules, one fund, no switching later.

**When it buys:** once a month, on the first trading day of the month, for a
fixed rand amount (yours: **R1,000**). The bot records the paper buy; you place
the real one at your broker that week. Same amount every month, whether the
market is up, down or boring.

**When it sells:** never. There is no sell function in `core_lane.py`. If you
need money, you stop adding — you do not sell into a dip.

**Why this suits you:** it needs no screens, no chart reading, and no decisions
on a day when you are tired, training or on prefect duty. It cannot be ruined by
a late GitHub run, a dead laptop you don't have, or a bad week of sleep. The
whole month's work is one purchase.

**What it does when the market is bad:** it keeps buying, at the same amount, on
the same date. That is not optimism, it is arithmetic — the measured cost of
trying to dodge the bad days is in §4, and it is brutal. Nothing in the plan
asks you to be brave on a red day; the plan asks you to be automatic.

**The one thing that can hurt you:** the fall, not the strategy. Over its
measured life this fund fell 34% once (March 2020) and took a year to get back to
even. Its data only starts in 2012, so it has never been through a 2008-style
crash in this dataset — **treat −34% as a floor, not a worst case.** If a −50%
paper loss would make you sell, then the amount you are putting in is too big.
That is the only sizing rule that matters.

---

## 3. Why not day trading, in your situation specifically

Three measured reasons and one life reason.

1. **It loses after costs.** On 1-hour bars, all six strategies tested lost money
   out of sample — and all six lost money *even with zero fees*, so the failure is
   the signal, not just the fee. On 4-hour bars there was a
   real edge before costs (+9.44%/yr) that needed costs under 24 bps per side to
   survive; the venue charges 25. Source: `research/results/report_income.md`.
2. **Trading more often multiplied the fee, not the edge.** The highest-frequency
   variants were the worst performers, by a wide margin.
3. **Anything I found that looked good died when the testing got honest.** The
   daily crypto rotation showed +16.54% out of sample and turns negative at
   100 bps round-trip costs (`shadow.py`). The 12-coin rotation made +25.5%/yr
   and then made +5.5% on a wider universe of the same kind of asset — the first
   number was the universe being lucky, not the strategy
   (`research/results/report_reliability.md`).
4. **You cannot watch it.** Day trading needs you at the screen during US or
   crypto hours; you have school, prefect duty and 15+ hours of training. A
   strategy that needs you at 02:00 is not a strategy for you, it is a second job
   you would quit in three weeks.

I would rather hand you a boring plan that survives your life than an exciting one
you cannot run.

---

## 4. The measured case for this exact plan

All figures total-return (dividends included), 5 bps per side, from
`research/results/report_index_core.md` (re-runnable: `python research/index_core.py`).

**Buying US$1,000 on the first session of every month, 2017-01 → 2026-11:**

| Fund | Months bought | Paid in | Worth at end | Money-weighted | Worst paper loss vs money paid in |
|---|---|---|---|---|---|
| URTH (MSCI World) | 119 | $119,000 | $229,451 | **12.73%/yr** | **−19.5%** (23 Mar 2020) |
| SPY (S&P 500) | 119 | $119,000 | $252,359 | 14.52%/yr | −14.5% (23 Mar 2020) |
| QQQ (Nasdaq 100) | 119 | $119,000 | $305,444 | 18.11%/yr | −4.9% (Dec 2018) |

Read the last column first. QQQ made the most and is the one I am *not* picking:
it is one industry in one country, and it fell 83% from 2000 to 2002
(`research/results/report_equity_lane.md`). You are 18 and this is your first
money — the drawdown you can sit through matters more than the return you can
brag about.

**Why monthly buying and not one big lump:** the money-weighted figure above is
lower than buy-and-hold in the same window (URTH 12.73% vs 11.70% headline — it
comes out ahead here because later money bought cheaper in 2020 and 2022, and
behind in other windows). Nothing about the timing is clever; the point is that
the amount you can actually afford each month gets invested instead of sitting in
a drawer.

**What trying to time it costs (2017-2026, URTH):**

| | A year |
|---|---|
| Held the whole time | 12.38% |
| Missed the 10 best days | 5.79% |
| Missed the 20 best days | 2.55% |
| Missed the 30 best days | −0.09% |

Thirty days out of about 2,400. That is the entire game. A timing rule has to
dodge the bad days *and* be present for the good ones, and nobody in this repo —
including the version of me that built it — managed that after costs.

**And the honest other side:** a US-heavy index has had a very good 15 years. SPY
made 6.67%/yr in 2003-2012 and 14.19%/yr in 2013-2026. The same asset, two
decades, wildly different outcomes (`report_index_core.md`, decades table). Do
not plan your life around 12% a year. Plan around "somewhere between 6% and 12%
on average, with a 30-50% hole at some point".

**ZAR warning:** all of this is measured in US dollars. Your rand return will
differ because the rand/dollar rate moves, and I have not measured that here.
Over long periods it has tended to soften the dollar's effect, not remove it.

---

## 5. Real-money protocol

### The seed

- **R1,000 a month, no lump sum.** That is your number, and it is what the repo
  now runs: `config.json` -> `core.monthly_usd: 57.47`, which is R1,000 at
  R17.40/$ (spot, 7 Dec 2026). The paper ledger's first entry is that exact buy,
  so the record starts from your real amount and not a flattering one.
- **Only money you would not need for five years.** Not school money, not race
  money, not emergency money. If a bad month would make you skip a buy, the
  amount is too big — that is a sizing problem, not a strategy problem.
- Never borrowed. Never money you would have to sell at the wrong time.

### The risk frame (this is the whole risk section)

| Setting | Value | Why |
|---|---|---|
| Risk per trade | **not applicable** | it is one holding, not trades. The "risk" is a temporary 30-50% paper fall |
| Max positions | **1 fund** | anything more is a decision you have to make, and decisions are what cost money |
| Daily loss limit | **none, deliberately** | a daily stop on a long-term holding locks in the loss. The measured alternative is worse than doing nothing |
| Kill switch | **three conditions, §8** | stop *adding*, never sell |
| Leverage / shorts / options | **never** | not measured here, not for a first account |

### The paper-to-real gate (numbers, not feelings)

Before a single rand goes into **the bot's trading lanes** (the trend lane or the
rotation lane — not the index core), all of these must be true:

1. **52 weeks** of paper running, uninterrupted.
2. **12 monthly core entries** recorded, each within **2%** of the model's price
   (that proves you can actually execute what the plan says).
3. For the trading lane you are considering: at least **20 closed trades or
   rebalances**, forward Sharpe **above 0 and within 0.5** of its backtest, and
   its worst fall **no worse than 1.5×** its backtest drawdown (−10% for the
   trend lane, −23% for the rotation lane).
4. **No more than 2** unexplained data faults in the whole year, and none on a
   buy day.

If any of that fails: the answer is no, and it costs you nothing — the paper year
was free, the index money is still yours and still invested, and you have learned
that a backtest is not evidence. **The gate is allowed to say no.** The bot cannot
promote itself; `paper/champions.json` has `automatic_promotion: false`.

If the gate passes, the first real amount for a lane is **the smallest your
platform allows**, with `risk_per_trade_pct` cut to 0.5. Widening it later is a
separate decision with its own year of evidence.

---

## 6. The schedule (SAST, phone only)

**Daily — 2 minutes, 07:00.**
Open the repo → **Actions** → the newest run of **core-index-lane** → read
`paper/core.txt`. It is one line:

```
2026-12-07 | CORE 1x $57 in -0.1% | URTH 0.290 units | paper | next buy next month
```

- `1x` = monthly buys recorded so far. `$57 in` = total paid in, which is your
  R1,000 at R17.40/$ (the ledger books dollars because the fund trades in
  dollars). `-0.1%` = paper gain at the last recorded price.
- `next buy next month` = everything is on track. `BUY DUE` = the month turned and
  no buy is recorded yet: tap **Run workflow** on `core-index-lane`, then place the
  real one at your broker.
- A red run means the lane refused to buy on bad data. It bought nothing; the
  monthly buy is still owed. See `docs/RUNBOOK.md` §2.

If you want the research view, `paper/summary.txt` holds the two paper trading
lanes (`ROT`, `TREND`). **They get no money this year.** Do not look for a trade
in them; there is nothing for you to do there.

That is the whole daily check. It is two minutes, and most days it is ten seconds.

**Buy day — 5 minutes, first trading day of the month, 18:00.**
1. Check `paper/core.txt`: the count should have gone up by one and it should say
   `next buy next month`.
2. If it still says `BUY DUE`, in Actions tap **core-index-lane → Run workflow**.
3. Place the same rand amount at your broker for the same fund — R1,000.
4. Done. Do not look at the price again that day.

**Weekly review — 30 minutes, Sunday 07:00.**
1. Read the summary line (1 min).
2. Open `paper/journal.jsonl`, read the last 7 lines (5 min). Anything marked
   `halted`, `ERROR` or `DATA`? Note it.
3. Open the newest run's log, search for `RISK` (3 min). Check
   `worst_case_loss` is not above about 2%.
4. Scan the week's runs for red X's (5 min). Red is the bot refusing to guess —
   a red run is not a loss.
5. Compare the units on `paper/core.txt` to your broker's units (10 min). They
   should match within rounding. If they don't, the broker is right, the paper
   is wrong.
6. Add one line to `docs/NOTES.md` in your own words: what happened, what you
   felt like doing, what you did instead (5 min). This is the most valuable file
   in the repo — it is the only place your discipline gets measured.

**Monthly review — 20 minutes, the Sunday after the buy.**
1. Update one row: month, amount bought, units, total paid in, total value.
2. Ask one question: *did I skip or change anything this month?* If yes, write
   down why. A skipped buy is the only mistake this plan can make.
3. Compare the paper lane's month to its backtest expectation. If a trading lane
   is outside 1.5× its backtest drawdown, it is on the stop list (§8).

**Quarterly — 30 minutes.**
Read the gate in §5 out loud and ask whether it passed. If not, the answer is no
for another quarter. That is the entire quarterly job.

Nothing here needs a computer. Everything is in the GitHub app and your broker's
app.

---

## 7. What R1,000 a month actually does

Your number, and it is the right shape: small enough that a bad year is annoying
rather than life-changing, and regular enough to be a habit instead of a bet.
Everything below regenerates with `python research/rand_plan.py`, which writes
`research/results/report_rand_plan.md`. Rate used: **R17.40 per US$1** (spot,
7 Dec 2026), so R1,000 = **$57.47** a month. That rate is the one soft number in
this page — you pay rand, the fund trades dollars, and next year's rate is
unknown.

**The measured plan, scaled to your amount** (R1,000 into URTH on the first
session of every month, 2017-01 → 2026-11, 5 bps per side):

| | Result |
|---|---|
| Months bought | 119 |
| Paid in | R118,997 |
| Worth at the end | **R229,446** |
| Profit | R110,449 |
| Money-weighted return | 12.73% a year |
| Worst paper gap to money paid in | −19.5% (23 Mar 2020) |
| That day, in rand | paid in R38,999, paper book said R31,407 — a hole of about **R7,600** |

That last row is the one to read twice. Ten years of R1,000 a month did work, and
in the middle of it there was a stretch where the phone would have shown you
R7,600 less than you had put in. Nothing is lost unless you sell in that stretch.

**Forward arithmetic — a calculator, not a forecast** (R1,000 added every month,
nothing sold, no lump sum):

| Years | Paid in | At 6% a year | At 12.73% a year |
|---|---|---|---|
| 5 | R60,000 | R69,486 | R81,763 |
| 10 | R120,000 | R162,473 | R230,614 |
| 20 | R240,000 | R453,439 | R994,946 |

The 12.73% column is the last decade repeating. It will not repeat. The 6% column
is a bad decade. **Plan on something between R70,000 and R230,000 after ten
years — not on R230,000.** At five years the honest range is R69,000-R82,000 on
R60,000 paid in: a small gain, because the years are what do the work.

**What the broker takes** (same measured run, only the cost changes):

| Cost per purchase | A year | Fees over the ten years |
|---|---|---|
| 0.25% | 12.69% | R297 |
| 0.50% | 12.64% | R595 |
| 1.00% | 12.55% | R1,190 |

A percentage fee is survivable at this size — 1% a purchase costs about 0.18
points a year. A **flat fee per ticket is the thing that bites**: at R25 a ticket,
twelve buys a year is R300, or 2.5% of the R12,000 you add, which is most of a
good year's growth. If your platform charges a flat fee, do not silently skip
months — the paper ledger would keep buying and stop matching your broker. Tell
me before the first real buy and I will switch the lane to one R3,000 buy every
third month, which cuts those tickets to four a year.

And the blunt part: R1,000 a month will not produce an income next year. It
produces about **R9,500-R21,800 in total growth after five years**, and a pot of
roughly R450,000-R1,000,000 after twenty. That is the honest timeline for "make
money by trading" — not next year, about two decades of boring. **Income scales
with capital plus time, not with cleverness.** R8,000 a month of income at 12% a
year needs about R800,000 invested. No strategy in this repo, or in any honest
one, skips the waiting.

---

## 8. What would make me stop

Print these. They are the only decisions you are allowed to make in a bad week.

1. **I skipped a monthly buy because I was scared.** Stop and fix the habit, not
   the strategy. Skipping is the one thing that is definitely wrong.
2. **A trading lane falls more than 1.5× its backtest** (−15% trend, −35%
   rotation). Stop that lane. It is not "cheap now"; it is broken relative to
   what it promised.
3. **Two data faults in a row on a buy day.** Stop the automation, buy it
   manually that month, and read `docs/RUNBOOK.md` §5.
4. **I need the money within three years.** Stop adding. Do not sell in a dip;
   sell on a planned date, in a calm week.
5. **Someone shows me a better strategy.** It gets 26 weeks of paper, at its own
   measured costs, before it gets a rand. A backtest is not evidence.
6. **My total platform cost is above 0.5% a year.** Change platform, not strategy.
7. **I catch myself checking prices more than twice a day.** The plan has become
   entertainment. Go back to the monthly date and stop opening the app.

---

## 9. Reproduce every number here

```bash
pip install -r requirements.txt
python research/fetch_equity.py        # free, keyless Yahoo daily bars
python research/index_core.py          # §4 tables, writes report_index_core.md
python research/rand_plan.py           # §7 rand tables, writes report_rand_plan.md
python research/equity_lane.py         # §1 walk-forward, 144 configs, 10 years holdout
python research/rotation.py            # the crypto rotation studies behind §3
python -m pytest -q                    # 89 tests, including the core lane's
```

If a number in this document ever stops matching those scripts, the script is
right and this document is stale. That is the point of writing it down.

---

## 10. What the bot now refuses to do

Added 2026-12-07. This is the machine, not advice. Every line below is enforced
in `execution.py` and has a test in `tests/test_execution_engine.py` that proves
the block actually blocks.

**It refuses a second attempt.** One entry per market per UTC session, ever. If
a trade stops out, that market is finished for the day — no re-entry in either
direction, no "better setup later".

**It refuses revenge.** A market that lost today is closed for the day. Two
losing trades in a row anywhere in the book close the whole book for the day.

**It refuses to add to a loser.** There is no code path that buys more of an open
position. No averaging in, no doubling down.

**It refuses to grow the size after a loss.** Risk per trade can only stay the
same or fall. The ceiling that gets recorded at the losing trade is the ceiling
the next trade uses, even if the config asks for more.

**It refuses to let one trade own the account.** Size comes from a fixed 1% of
equity to the stop, then is capped at 25% of equity per position, $25,000 per
trade, and 50% total exposure across the book. On a R10,000 account that is a
R2,500 position, not the $173,578 the old log showed.

**It refuses to trade through a bad day or a bad week.** 3% down on the day, 5%
down on the week, or 12% below the peak (the existing kill switch) and no new
entries. A 2.5% down day or two losses in a row also starts a cool-down, and the
journal says which one fired.

**It refuses trades that cannot pay for themselves.** Costs are charged inside
the engine: 25 bps fee + 5 bps slippage + 4 bps spread, so 64 bps for a round
trip. A trade whose expected edge is below that is refused, and so is one whose
costs are more than a quarter of the risk it is taking. Recorded P&L is after
those costs. Honest caveat: the daily trend lane has no measured per-trade edge,
so it is tested against a deliberately conservative 90 bps assumption
(`engine.assumed_edge_bps`). That assumption is not evidence.

**The one line you read.** `paper/summary.txt`. If it ends with
`| guards 2 refusals`, the last line of `paper/journal.jsonl` names the market
and the rule that refused it, in the same sentence. On a quiet day it ends at
`| paper` and there is nothing to do.

**What this engine is not.** It does not create an edge and it does not pick a
strategy. ORB and CRT ship wired in but switched off (`engine.strategies` in
`config.json`, both `false`), because their rules have not been measured — the
locked ORB-vs-CRT head-to-head supplies the rules and the numbers. Until that
lands, enabling either flag is a research experiment, not a trade.
