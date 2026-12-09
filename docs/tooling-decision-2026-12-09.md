# Nitro Tooling Decision — 9 December 2026

**Read this first.** The bot is not behind because it lacks tools. It is behind because
the edge is not proven yet, and because the schedule can miss a whole day without telling
anyone. Both are fixable this week, for R0. Installing more libraries would make the bot
bigger, not better.

Everything below was checked today, 2026-12-09. Sources and dates are at the end.

---

## 1. Market data — 1-minute US index futures and ETFs

There is **no free, real-time, keyless CME futures feed**. That is the honest starting
point. What exists is delayed equity data and delayed or proxy futures data.

| Source | Free, no card | 1-min bars | The catch | Verdict |
|---|---|---|---|---|
| **Yahoo** (what we use) | Yes, no key | Yes, last 30 days | Unofficial, delayed, 8 days per request, 429s, no SLA, personal use only | **Keep** |
| **Alpaca Basic** | Yes | Yes, back to 2016 | IEX only (~2.5% of volume), no futures, latest 15 min restricted | **Use as second source** |
| **Twelve Data Basic** | Yes | Yes | 8 calls/min, 800/day, ETFs yes, futures no, personal use | **Skip** — quota too small for 15-second polling |
| **Massive / Polygon free** | Yes | "End of day" only | 5 calls/min | **Skip** |
| **Tiingo free** | Yes | IEX intraday | 50/hour, 1,000/day, 500 symbols/month, needs a key | **Later, maybe** |
| **Finnhub / Alpha Vantage** | Yes | No usable free candles | 25/day or candles are paid | **Skip** |
| **Dukascopy via dukascopy-node** | Yes, no key | Yes, years of history | Index CFDs, not CME futures; unofficial; personal use | **Research only** |
| **Databento** | Credit only | Yes | The credit expires | **Out by your rule** |
| **IBKR** | Paper account | Yes | Needs a running TWS/Gateway — cannot run in Actions | **Out** |

**The real data problem is not the library. It is the label.** Our Nitro lane fetches
`QQQ`, `SPY`, `GLD` and `DIA` and books them as `MNQ`, `MES`, `MGC` and `MYM`. The paper
result is an ETF result with a futures name on it. The ETF closes at 16:00 ET; the future
nearly does not. Their prices differ by a basis that moves.

Free 1-minute `NQ=F` and `ES=F` do exist on Yahoo for the last 30 days. So fixing this is
possible without paying. But the front month rolls, and a roll is a price jump that a
backtest can trip over. That is a **strategy-data decision for you**, not an install. I did
not change it.

---

## 2. Backtesting and statistics

We already have a working engine, honest out-of-sample reports, a paper book and a test
suite. A second backtester would give two sources of truth, and no extra edge.

| Tool | Licence | Alive? | Verdict |
|---|---|---|---|
| **arch** | NCSA (like MIT) | 9.0.0, 2026-11-11 | **Install — research only.** Gives White/Hansen SPA (Reality Check) and block bootstrap |
| **oos-lab** | MIT | 0.4.0, 2026-06-24, 6 months old | **Learn from.** Copy the deflated-Sharpe and PBO formulas; too young to depend on |
| **vectorbt** | Apache 2.0 **+ Commons Clause** | 1.2.0, 2026-10-19 | **Skip.** Not OSI open source; a second engine |
| **pybroker** | Apache 2.0 **+ Commons Clause** | 2.0.3, 2026-11-15 | **Learn from.** Walk-forward is well done; licence friction |
| **backtesting.py** | AGPL-3.0 | 0.6.6, 2026-07-22 | **Learn only.** Copyleft |
| **NautilusTrader** | LGPL-3.0 | 1.231.0, Aug 2026 | **Learn only.** Far too heavy for two trades a day |
| **QuantConnect LEAN** | Apache-2.0 | Active, Dec 2026 | **Skip.** C# core, heavy install |
| **zipline-reloaded** | Apache-2.0 | 3.2.1, Oct 2026 | **Skip.** Daily equity focus |
| **backtrader** | GPL-3.0 | Last push 2024-08-19 | **Skip.** Effectively dead |

The one statistical test worth adding is **SPA**: "is the best of the variants I tried
better than a benchmark, after allowing for the number of variants?" That is exactly the
question our parameter search keeps dodging. `arch` does it in about six lines.

Deflated Sharpe is about 25 lines of arithmetic. Build it, do not import it.

---

## 3. Execution and broker adapters

This is the area where the install temptation is highest and the value is lowest — because
we already built the safe path, and live is blocked on KYC anyway.

| Tool | Licence | Alive? | Verdict |
|---|---|---|---|
| **OpenApiPy** (cTrader) | MIT | Last commit 2024-08-07; 0.9.3 yanked | **Read only.** Stale, Twisted, and it has a shared send-queue bug between demo and live clients in one process |
| **alpaca-py** | Apache-2.0 | 2026-11-05 | **Skip.** Our raw REST path has three dependencies; this would add a tree |
| **ib_async** | BSD-2 | 3.1.0, 2026-12-07 | **Learn only.** Needs a gateway process; cannot live in Actions |
| **ib_insync** | BSD-2 | Archived, last release Jul 2023 | **Skip.** Superseded |

Our own `ctrader_lane.py` transport already refuses any host but the demo and any account
but 5385798. That guard is worth more than any library here. Keep it.

---

## 4. Always-on — what is actually stopping us

### GitHub's cron is not a clock

Three independent measurements in late 2026:

- Four public 15-minute workflows: **64% of slots ran**, median **7.4 minutes late**.
- Two daily workflows: ran every day, but **2–4 hours late**, sometimes more than 9.
- A 5-minute workflow: **15 runs out of 2,016 slots** in seven days, with a 25-hour gap.
- GitHub's own docs: runs "can be delayed", and "some queued jobs may be dropped" — with
  no failure recorded and no replay.

### Our five real failure modes

1. **The job must start within 15 minutes of 14:20 UTC.** The lane stands down if it
   begins more than 5 minutes after 09:30 ET (`_session_state`, "late start"). A routine
   15-minute cron delay loses the whole day. Silently.
2. **A dropped slot loses the day.** No run, no email, no red mark anywhere.
3. **The 240-minute cap can strand an open trade.** The job is killed at 240 minutes. The
   `if: always()` step saves state, so the position stays in the book with no exit. The
   next day's run may stand down as late, so the position sits there.
4. **Yahoo throttles us mid-session.** Every 15 seconds we fetch 1-minute and 730 days of
   hourly bars for four symbols — 8 requests, about 32 a minute, roughly 7,000 a session.
   A 429 shows up as "data failed" and that symbol is skipped for the poll.
5. **The commit can lose the state.** Four 8-second retries against other workflows on the
   same branch. If all four fail, the next run may re-enter a trade it already holds.

Two notes on the caps: GitHub allows **360 minutes** per job, so our 240 is self-imposed.
The US session needs about 220, which leaves 20 minutes of margin. In summer (EDT) the
run would need 280, so the 13:20 UTC line must replace the 14:20 one, not join it — as the
workflow comment already says.

### Free hosts: there is no free 24/7 Python host without a card

| Host | Free? | Card? | Can it stay up? |
|---|---|---|---|
| GitHub Actions | Yes | No | No, but it can run a 3.5-hour job |
| Cloudflare Workers | Yes | No | No — 10 ms CPU, no pandas |
| Render | 750 h/month | No | No — sleeps after 15 min |
| Railway | $5 usage/month | No | No — sleeps after 5–10 min |
| Fly.io | $5/month | **Yes** | Out by your rule |
| Oracle / Google / AWS | "Always free" | **Yes** | Out by your rule |

**Verdict: stay on GitHub Actions. Do not move.** "Always up" for this bot means
*always attempted and always watched*, not a server that never sleeps.

### The watchdog

**Healthchecks.io**, free plan: 20 checks, no card, email/Slack/Telegram alerts. Our job
pings a URL at the start and at the end. If no ping arrives by 14:10 UTC, you get a
message. That is the whole design.

`UptimeRobot` free is website-only — heartbeats are a paid feature. `cron-job.org` can call
the GitHub dispatch API, but that puts a repo token in a third party. Only do that if the
watchdog shows repeated misses.

---

## 5. Quality bar

| Item | Licence | Verdict |
|---|---|---|
| **hypothesis** | MPL-2.0 | **Install — tests only.** Property tests for sizing: never negative, never above caps, always monotonic in risk |
| **pydantic** | MIT | Optional. A 40-line config validator does the same job with no dependency |
| **quantstats** | Apache-2.0 | **Skip.** We read one line on a phone, not a tearsheet |
| **riskfolio-lib / PyPortfolioOpt** | BSD / MIT | **Skip.** Portfolio tools for a one-instrument lane |
| **matplotlib / plotly charts** | BSD / MIT | **Skip** for now. No decision depends on a chart |

One property-test file on position sizing is worth more than every chart library here.

---

## 6. The three changes that would most improve the bot this week

| # | Change | Effort | Risk |
|---|---|---|---|
| 1 | **Dead-man ping.** Ping Healthchecks at loop start and at clean exit; alert if no ping by 14:10 UTC. Wrap it so a failed ping can never fail the job. | 30 min | Very low |
| 2 | **Start earlier and wait.** Move the cron to about 13:50 UTC and let the loop wait for 09:30 ET. Do **not** touch the 5-minute late-start guard. | 15 min | Low |
| 3 | **Data diet.** Fetch the hourly frame once an hour, poll 1-minute only, and back off on 429. | 2–3 h | Low |

Why these three: they remove the failure modes that cost whole days, and none of them
changes a trading rule. Together they are worth more than any library in this document.

Next week, in order: Alpaca IEX as a second ETF source with a price cross-check; then the
ETF-versus-futures question, which is yours to decide.

---

## 7. What to build, not install

- **The watchdog step** — five lines and one secret. No service logic to trust.
- **Deflated Sharpe** — 25 lines, no licence, no supply chain.
- **Config validation** — 40 lines, stops a typo from becoming a trade.
- **Contract-aware futures feed** — no free library knows about rolls. We would have to
  write the roll rule ourselves anyway.
- **Catch-up logic** — "if today has no session and the open was missed, say so loudly".
  This is ours because only we know what a missed session means.

Rule of thumb: if it is under 100 lines and touches money, we write it and we test it.

---

## 8. Hyped, and would not help us

- **AI/LLM trading agents.** They add a non-deterministic step to a rule-based lane.
- **NautilusTrader, LEAN, vectorbt** for two trades a day. Wrong tool, large surface.
- **"Free VPS" lists.** Every one needs a card now, or sleeps.
- **Paid data trials.** They expire. Your rule already excludes them.
- **Docker, Kubernetes, Prometheus, Grafana** for one Python file.
- **More indicators, more timeframes, more symbols.** That is how the search-space
  overfitting gets worse, not how the edge gets better.
- **Crypto grid or martingale bots.** Different game, and a losing one.

---

## 9. The truth

The bot is already sound in the parts that usually break: it is paper-only, it has a
kill switch, an overlap lock, a state file that stops double orders, a large test suite and
honest reports that include the failures.

What it does not have is a **proven edge**. The Nitro block books a measured net edge of
`0.0` bps and a 2 bps slippage assumption. Until the paper record shows positive net
expectancy over 100+ trades, every extra tool only makes the measurement cleaner. Cleaner
measurement is worth doing. It will not turn a flat edge into a profitable one.

So: fix the two silent failures, add one honest statistical test, and let the paper record
run. That is the top-performer move. A shopping list is not.

---

## Sources (checked 2026-12-09)

- Yahoo limits: yfinance README and source (`1m` = 30 days, 8 days per request; Apache-2.0
  code, personal-use data). yfinance 1.8.0 released 2026-11-03.
- Alpaca Basic: docs.alpaca.markets "About Market Data API" (free, IEX, 200/min, since 2016,
  latest 15 min restricted) and the jorgai.com plan check of 2026-11-19.
- Twelve Data: twelvedata.com/pricing (8/min, 800/day, internal non-display).
- Massive/Polygon, Tiingo, Finnhub, Alpha Vantage: marketparquet.com pricing guide
  2026-11-03 and stashgamma.com comparison 2026-08-14.
- Dukascopy: npm registry, dukascopy-node 1.52.0, MIT, published 2026-12-06.
- GitHub cron behaviour: GitHub docs (events that trigger workflows, Actions limits);
  hibikihata.com 2026-11-12; hyperping.com 2026-10-08; drumbeats.io 2026-12-01.
- Hosts: fly.io/pricing; railway.com/docs free plan; render.com and the 2026-12-03
  fastero.com comparison.
- Watchdog: healthchecks.io/pricing (20 checks, no card); uptimerobot.com free plan.
- Licences and dates: vectorbt PyPI; pybroker LICENSE and releases; backtesting.py 0.6.6;
  nautilus_trader README; zipline-reloaded PyPI; backtrader last push; arch 9.0.0;
  oos-lab 0.4.0; spotware/OpenApiPy repo and PyPI; ib_async releases; alpaca-py PyPI.

---

**Title:** Nitro Tooling Decision — 9 December 2026.
**Do next:** add the free dead-man ping, then move the cron to 13:50 UTC so a late start cannot lose the day.
**Need from you:** one decision only — keep trading the ETF as a stand-in for the future, or switch the lane to `NQ=F` and accept contract rolls.
