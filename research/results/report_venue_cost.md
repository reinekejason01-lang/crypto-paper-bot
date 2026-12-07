# What a round trip actually costs on Alpaca, and what changes when you use it

2026-12-07. Measurement and proposal only: no entry, stop, target, sizing or
floor rule was changed to produce any number below.

## 1. Where 64 bps came from

`execution.Costs` defaults are 25 bps "fee" + 5 bps slippage + 4 bps spread,
doubled for the round trip. They were written before this bot traded ETFs, as a
pessimistic crypto-retail assumption. They were never checked against the venue
this bot trades. Nothing measured them; nothing could have.

## 2. What the venue actually charges

| Item | What it is here | Source |
|---|---|---|
| Commission | Zero on US-listed ETFs for self-directed API accounts | Alpaca Broker Fee Schedule, Nov 17 2026 — no commissions except index options, the Elite smart router, and non-retail flow: https://files.alpaca.markets/disclosures/library/BrokFeeSched.pdf |
| Commission, second read | "we do not charge a commission for trades … relevant SEC and FINRA fees may apply" | Alpaca support, commission and clearing fees: https://alpaca.markets/support/commission-clearing-fees |
| Sell-side regulatory | SEC Section 31 at $20.60 per million of sales = 0.206 bps, sales only; FINRA TAF $0.000195/share, paused for sales 1 Oct–31 Dec 2026 | SEC Fee Rate Advisory 2026-2: https://www.sec.gov/rules-regulations/fee-rate-advisories/2026-2 ; FINRA information notice: https://www.finra.org/rules-guidance/notices/information-notice-20260317 |
| Fill risk | Market orders "may be executed at a price different from the quoted price"; stop orders become market orders when triggered; limit orders may not fill at all | Alpaca docs, orders at Alpaca: https://docs.alpaca.markets/docs/orders-at-alpaca |

Both commission sources agree: zero. The two that could disagree — your "quoted
spread is about 1 bps" and my measured one-cent tick — differ only by rounding,
and the difference is in the conservative direction, which is the right way for
it to be wrong. Details in the next section.

## 3. What the bars say, measured on the same 59 sessions the backtest uses

From `research/venue_cost.py` (5-minute bars, 09:30–16:00 ET, four ETFs):

| Symbol | One cent in bps | Entry slip median | Stop gap median | Stops observed |
|---|---|---|---|---|
| QQQ | 0.14 | −0.00 bps | 7.65 bps | 26 |
| SPY | 0.13 | −0.07 bps | 3.97 bps | 25 |
| GLD | 0.27 | −0.00 bps | 5.13 bps | 27 |
| DIA | 0.19 | +0.05 bps | 4.49 bps | 22 |

Two honest caveats, because they change how much these numbers are worth:

- **The entry-slippage column is not evidence of free entries.** Five-minute bars
  are continuous: one bar's open is the previous bar's close, so a break measured
  against the prior close is ~0 by construction. It cannot see intrabar impact.
  The only defensible statement from bars is that entry cost is below one tick,
  which is why the model allows a full tick for it rather than 0.
- **The Roll spread estimator returns 0.00 on all four symbols.** At 5-minute
  resolution with these tick sizes it degrades to zero, i.e. it failed, and it is
  reported here as a failure rather than as a free spread. The spread basis is
  the one-cent tick instead: at $340–$720 per share, one cent is 0.13–0.27 bps,
  so your "about 1 bps" is conservative by four to seven times. I used the
  conservative side.

## 4. The model, and what it costs

One knob, in bps of notional for the whole round trip, in `cost_model.py`:

- commission 0
- sell-side SEC fee 0.21
- one cent of spread crossed, both sides ~0.3
- one tick of adverse fill on a market-on-break entry ~0.2
- expected gap through stops, 4–8 bps on the ~40% of trades that stop, ~2.5

≈ 3.2 bps, rounded up to **4 bps round trip** as the default. That is the number
now in `config.json` (`fee 0, slip 2, spread 0` — two sides of 2 bps) and in
`cost_model.DEFAULT_ROUND_TRIP_BPS`. The old 64 bps remains reachable, unchanged,
as `cost_model.STRESS_ROUND_TRIP_BPS`.

## 5. Every variant at every cost level

`research/nitro_cost_sweep.py`, 59 sessions, four ETFs, both bias policies, five
stop floors. Net R summed over all trades; cost does not change which trades are
taken, only what they pay.

| floor | policy | n | 1 bps | 2 bps | 4 bps | 6 bps | 10 bps | 64 bps |
|---|---|---|---|---|---|---|---|---|
| 0.05% | naked | 191 | −0.1 | −18.3 | −54.8 | −91.3 | −164.2 | −1149.1 |
| 0.05% | bias  | 83 | −2.1 | −10.5 | −27.3 | −44.1 | −77.7 | −531.3 |
| 0.10% | naked | 117 | **+2.4** | −4.8 | −19.3 | −33.7 | −62.6 | −452.9 |
| 0.10% | bias  | 45 | **+1.4** | −1.5 | −7.3 | −13.1 | −24.8 | −181.9 |
| 0.15% | naked | 62 | −0.4 | −3.1 | −8.4 | −13.7 | −24.4 | −168.3 |
| 0.15% | bias  | 22 | −3.7 | −4.7 | −6.7 | −8.7 | −12.7 | −67.1 |
| 0.20% | naked | 40 | −7.7 | −9.1 | −11.8 | −14.6 | −20.1 | −94.4 |
| 0.20% | bias  | 11 | −4.0 | −4.4 | −5.1 | −5.9 | −7.4 | −27.4 |
| 0.25% | naked | 29 | −7.3 | −8.2 | −9.9 | −11.7 | −15.2 | −62.4 |
| 0.25% | bias  | 8 | −2.0 | −2.2 | −2.7 | −3.1 | −4.1 | −16.7 |

**Break-even round-trip cost**, where each variant's sum R crosses zero:

| floor | policy | break-even bps |
|---|---|---|
| 0.05% | naked | 0.99 |
| 0.05% | bias | 0.75 |
| 0.10% | naked | 1.33 |
| 0.10% | bias | 1.48 |
| 0.15% | naked | 0.84 |
| 0.20% and above | either | already negative gross |

## 6. The finding, stated plainly

**At the honest cost of 4 bps, nothing here makes money.** Not one cell in the
table is positive at 4 bps, 6 bps, 10 bps or 64 bps. The line for the whole rule
set sits at **about 1 bps round trip** — and no retail venue offers that.

That is worth sitting with, because it is not the answer the question expected.
Correcting 64 → 4 bps removed a large, real distortion: at 0.25% and 64 bps the
gate charged 62.4R of cost for 29 trades and the bot took 8. At 4 bps the same
floor costs 9.9R over 29 trades. The cost model was wrong by 16x and it mattered.

But it was not what was refusing the trades that would have won, and fixing it
does not turn the strategy positive. The gross edge is about **0.095R per trade**
(191 naked trades at the 0.05% floor gross +18.1R). The notional-to-risk ratio
is ~19x, so 1 bps of round-trip cost eats 0.095R — exactly the whole edge. The
strategy's entire gross profit is one basis point wide. Any real venue is wider
than that.

So: the margin is not thin, it is absent, and the number of bps at which it stops
making money is about 1. At 2 bps it is already down 18.3R over 59 sessions.

None of this is a cost problem to fix in the cost model. Making a strategy
profitable by lowering the cost assumption below what the venue charges is the
one thing this exercise was meant not to do, and 1 bps is below what any
commission-free broker can offer once the spread and the stop gaps are counted.

## 7. The 0.25% stop floor — proposal only, no change made

What the floor does under the corrected cost is arithmetic, not judgement. The
engine refuses a trade when round-trip cost exceeds 25% of the risk budget, which
reduces to `risk_pct < bps / 25`:

| Round trip | Smallest stop that passes the 25% gate |
|---|---|
| 64 bps | 2.56% |
| 10 bps | 0.40% |
| 6 bps | 0.24% |
| **4 bps (measured)** | **0.16%** |
| 2 bps | 0.08% |

So the original reason for 0.25% is gone: at real cost the gate needs only 0.16%,
and 0.25% is no longer forced by cost. What the evidence says about the floor
itself is less comfortable — every floor loses at 4 bps, and lowering it buys
samples, not money (0.05%: 191 trades, −54.8R; 0.10%: 117 trades, −19.3R; 0.15%:
62 trades, −8.4R; 0.25%: 29 trades, −9.9R on naked). Per trade, 0.10% and 0.15%
are the least bad (−0.165R and −0.135R); 0.25% is −0.341R on 29 trades, a sample
too small to rank.

**Proposal, for you to accept or reject — nothing has been changed:** keep the
0.25% floor. It is no longer justified by cost, but no lower floor is better on
the corrected numbers, and 0.25% has the least exposure while the edge question
is open. If you want more setups in the log to judge with, 0.20% is the lowest
floor that still clears the 25% gate at 4 bps with room; it costs about the same
per trade (−0.296R) and takes 40 trades instead of 29. I would not go below 0.20%
while cost is 4 bps — the gate would start refusing trades for cost reasons again,
which is the exact confusion we just removed.

## 8. Today's six direction-refused setups, at the corrected cost

All six would have been long into a BEAR bias and were refused for direction.
Three hit target, three stopped. Gross +1.50R.

| Market | TF | Stop risk | Outcome | Gross | at 1 bps | at 2 bps | at 4 bps |
|---|---|---|---|---|---|---|---|
| QQQ | 15m | 0.121% | target | +1.50R | +1.42R | +1.34R | +1.17R |
| SPY | 15m | 0.094% | target | +1.50R | +1.39R | +1.27R | +1.08R |
| GLD | 15m | 0.083% | stop | −1.00R | −1.12R | −1.24R | −1.48R |
| GLD | 30m | 0.274% | stop | −1.00R | −1.04R | −1.07R | −1.15R |
| DIA | 15m | 0.140% | stop | −1.00R | −1.07R | −1.14R | −1.29R |
| DIA | 15m | 0.044% | target | +1.50R | +1.43R | +1.35R | +0.59R |
| **Total** | | | | **+1.50R** | **+0.86R** | **+0.22R** | **−1.07R** |

At 64 bps the same six were −39.66R, which is the number that made the cost model
look like the villain. At the measured 4 bps they are −1.07R: a small loss, not a
massacre, and not the winners the 64 bps story implied either. At 2 bps they are
a rounding error. The honest summary is that the day was a coin flip and the
venue turned it into a slight loss — which is also what the 59-session evidence
says about the strategy with the direction filter on.

## 9. What would have to change (options, not proposals I have applied)

- The target is 1.5R and the stop is hit about half the time. Raising the reward
  multiple is a rule change, and not mine to make.
- Wider stops mean smaller notional for the same risk, which lowers cost in R —
  but the stop floor is the thing under review, so this is circular.
- More sessions, not more floors: 8–29 trades cannot distinguish −0.34R from 0.
  The 0.05% floor's 191 trades are the only sample big enough to say anything,
  and it says the edge is one basis point wide.

## Reproduce

```
python research/venue_cost.py          # the measurements in section 3
python research/nitro_cost_sweep.py    # the tables in sections 5 and 6
python research/nitro_skip_review.py --day 2026-12-07   # section 8
```
