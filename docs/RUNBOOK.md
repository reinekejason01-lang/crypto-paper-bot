# Runbook — what to do when the bot does something odd

Written for a phone. No code reading required. Every step is a tap or a
single copy-paste.

The bot is a **paper** account. The money is simulated: it starts at $100,000
of pretend dollars. Nothing in this repo can spend real money unless two
separate switches are flipped on purpose (`BOT_MODE=live` and `ALLOW_LIVE=true`),
and that is not something you should do from this runbook.

---

## 1. The two lines

**First, the plan.** Open `paper/core.txt`. It is one line:

```
2026-12-07 | CORE 1x $250 in -0.1% | URTH 1.260 units | paper | next buy next month
```

- **CORE** — the monthly index buy. `1x` = one monthly purchase recorded,
  `$250 in` = total paid in, `-0.1%` = paper gain at the last recorded price,
  `1.260 units` = what the paper ledger owns.
- **next buy next month** — everything is on track. **BUY DUE** means the month
  has turned and no buy is recorded yet: run the core job (below) and place the
  real one at your broker.
- **paper** — simulated. The bot has never placed a real order for this lane and
  cannot; `core_lane.py` has no broker client.

**Second, the research.** Open `paper/summary.txt`. It is the two paper trading
lanes, which get **no money this year**:

```
2026-12-07 | ROT +1.24% MTD DD -8.5% 62% months+ | TREND +0.80% MTD DD -9.9% 33% months+ | paper
```

- **ROT** — the rotation paper lane (20 coins, weekly rebalance).
- **TREND** — the trend lane on BTC and ETH.
- **% MTD** — how much that lane is up or down **this month**, as a percentage.
  This is the only performance number that matters; it is always a %, never money.
- **DD** — the worst fall from a previous peak, as a %. `-8.5%` means "at its
  worst it was 8.5% below its best".
- **months+** — out of all the months so far, how many ended in profit.
- **paper** at the end means this is simulated, not real money.

Two extra things you might see:

- **TREND DATA ERROR …** — the price feed failed. Not a market event. Go to §5.
- **ERROR state:unreadable** at the end — the bot's memory file is damaged.
  Go to §4. Do not skip this one.

## 2. A run went red (a red X in the Actions tab)

Red means the bot stopped on purpose instead of guessing. That is the safe
direction. In the GitHub app:

1. Open the repo → **Actions** tab.
2. Tap the red run.
3. Tap the step called **Run one bot cycle** (or **Run the core lane** for the
   `core-index-lane` workflow).
4. Read the last 15 lines and find one of these words:

| You see | What it means | What to do |
|---|---|---|
| `ACCOUNT ERROR` | Alpaca did not answer, so no orders were sent. | Wait for the next run. If it stays red for 2 hours, check Alpaca's status page. |
| `DATA ERROR` or `TREND DATA ERROR` | The price feed failed or went quiet. | §5. |
| `CORE DATA ERROR` or `CORE: ... old` | The free price feed failed, or the last close is stale, so the plan lane refused to buy. | Nothing was bought. Run it again later the same day; if it is still red, buy that month's amount yourself at your broker. |
| `STATE ERROR` | The bot's memory file is damaged. | §4. Do not just delete it. |
| `CORE ledger unreadable` | The plan lane's paper ledger is damaged. | Do not edit it. Copy `state/core_ledger.json` somewhere, then ask for help. |
| `Missing Alpaca credentials` | The two repo secrets vanished or were renamed. | Settings → Secrets and variables → Actions → re-add the two Alpaca secret names. Never paste a secret into a file or a chat. |
| `Unknown system(s)` or `risk_per_trade_pct` | `config.json` has a typo or an unsafe number. | Fix `config.json` on the GitHub website; the message names the exact field. |

Nothing is lost by a red run: the state step still commits, so the next run
starts from the same book. A missed monthly buy is the one thing that matters —
it is still owed, and the line will say `BUY DUE` until it is recorded.

## 3. Stop the bot in one step

GitHub app → repo → **Actions** → **crypto-paper-bot** (or **core-index-lane**)
→ the `···` menu → **Disable workflow**.

That is it. No new runs start. Nothing is sold, nothing is deleted, and the
paper curve stays as it is. To start again, the same menu → **Enable workflow**.

Stopping the bot never sells the index. The plan lane has no sell path at all.

## 4. Restore the memory file (state) from its backup

The bot keeps two copies of its memory:

- `state/state.json` — the current book (what it thinks it holds).
- `state/state.backup.json` — the previous good copy. The bot writes this
  **before** every save, so it is one step behind, never half-written.

If a run says `STATE ERROR`, the current file is damaged. Put the backup back:

**On a phone, no terminal:**

1. GitHub app → `state` folder → tap `state.backup.json`.
2. Tap the pencil (edit), select all, copy.
3. Go back, tap `state/state.json`, pencil, select all, paste over it.
4. Commit the change (any message, e.g. "restore state").
5. Run the bot once from **Actions → crypto-paper-bot → Run workflow**.

**With a terminal:**

```
python bot.py --restore-state
```

It copies the backup over the current file and refuses if the backup itself is
damaged. If it says there is no backup, do not invent one: stop and ask for
help, because the bot will not trade without a trustworthy book.

## 5. A quiet market or a broken feed?

They look similar from outside. The log tells them apart:

- **Quiet market** — the line for each coin says `FLAT … no entry signal`, and
  the summary shows a normal % for the day. Nothing is wrong. The bot is
  waiting, which is most days.
- **Broken feed** — you see `DATA ERROR`, `TREND DATA ERROR`, or `DATA …
  only 120 closed bars, need 260`. The bot placed **no orders** for that coin
  and the run went red on purpose.

If it is a broken feed:

1. Check another website shows a BTC price (any exchange). If yes, the market
   is fine and the feed is the problem.
2. Wait 10 minutes. The bot retries by itself on the next run, and it already
   retries failed requests three times inside a run.
3. Still red after an hour? Open `logs/bot.log`, search for `DATA ERROR`, and
   note the coin and the HTTP code (e.g. `HTTP 503`). That is the whole report
   someone needs to fix it.

A feed older than 36 hours is treated as broken: no orders, red run.

## 6. What "risk" means on the line that starts with RISK

```
RISK equity=$100,000.00 (SIMULATED paper) open_positions=1/2 exposure=25.0% of equity worst_case_loss=1.0% of equity
```

- **equity** — the pretend account value. Labelled simulated so it is never
  mistaken for a bank balance.
- **open_positions 1/2** — it holds 1 position and is allowed at most 2.
- **exposure 25.0%** — a quarter of the account is in the market.
- **worst_case_loss 1.0%** — if every stop were hit at once, the account would
  lose about 1% of its value. That is the risk line you can check at a glance.

If `worst_case_loss` is ever much bigger than about 2%, something is wrong with
a stop; stop the bot (§3) and ask for help.

## 7. The daily loss limit

If the account falls 3% in one UTC day, the bot stops opening new trades until
the next UTC day. It still allows exits. The log says `KILL SWITCH ACTIVE`, and
that is the limit working, not a bug. It resets by itself at midnight UTC.

## 8. Words in the log, in plain English

| Log word | Meaning |
|---|---|
| `ENTRY` | It bought. |
| `EXIT` | It sold. |
| `HOLD` | It owns it and is leaving it alone. |
| `FLAT` | It owns nothing in that coin. |
| `SKIP` | A rule blocked a trade (limit reached, size too small, kill switch). |
| `already processed` | It has already acted on this candle; it will not double up. |
| `RECONCILE` | It compared its memory with Alpaca and corrected a mismatch. |
| `DATA FALLBACK` | Alpaca's feed failed, so it used Coinbase instead. The summary says so too. |
| `CORE BUY` | The plan lane recorded this month's paper index buy. No order was sent. |

## 9. If you are unsure

Stop the bot (§3). A stopped bot cannot lose anything. Then send the last 20
lines of `logs/bot.log` — that is enough for anyone to see what happened.
