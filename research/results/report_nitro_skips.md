# Skipped setups: what the lane threw away, and what it would have done

Two things were added on 2026-12-07, neither of which changes a rule:

1. **Skip telemetry.** Every time the lane declines a setup it now writes the
   setup's levels to `paper/nitro_skips.jsonl`: market, timeframe, bias,
   setup direction, the reason code, candle 3's window, the trigger level, and
   the entry, stop, target and risk the rules would have used. Before this, a
   refusal left nothing behind -- 25 longs were discarded against a bearish
   bias and not one of their prices was kept.
2. **This review.** `research/nitro_skip_review.py` replays those refusals on
   1-minute bars, to the 13:00 ET flat, with the same entry, target, 1.5R stop
   and "a bar that touches both is a stop" pessimism the lane uses.

The decision path is unchanged. `tests/test_nitro_crt_skips.py` replays twelve
frozen sessions through the planner and requires the trades and the skip codes
to match output captured from the shipped code before the telemetry was added.

## Session 2026-12-07: 0 trades, and why

The lane recorded 0 trades and a session-long BEAR bias. Rebuilt from bars, 25
setups formed across the four markets. Every one of them died somewhere, and
this is the whole ledger:

| Where it died | Setups | Of which actually broke their level |
| :--- | ---: | ---: |
| Candle 3 outside the 09:30-12:00 entry window | 9 | 0 |
| Wrong direction against the 1h bias | 12 | **6** |
| Candle 3 closed without breaking candle 2 | 2 | 0 |
| Stop tighter than the 0.25% floor | 2 | 2 |
| **Would have been traded** | **0** | 0 |

So of the 25 refusals, only 8 ever became a break of candle 2's level, and of
those 6 were blocked by direction and 2 by the stop floor. The lane's zero is
reproduced exactly by the rules; nothing was lost in the plumbing.

## The question he asked: what would those wrong-direction longs have done?

Six of them were real trades in everything but permission. Replayed:

| Market | TF | Side | Entry (ET) | Risk | Outcome | Gross R |
| :--- | ---: | :--- | :--- | ---: | :--- | ---: |
| QQQ | 15m | long | 11:50 | 0.121% | target | +1.50 |
| SPY | 15m | long | 11:50 | 0.094% | target | +1.50 |
| DIA | 15m | long | 11:52 | 0.044% | target | +1.50 |
| DIA | 15m | long | 11:17 | 0.140% | stop | -1.00 |
| GLD | 15m | long | 11:16 | 0.083% | stop | -1.00 |
| GLD | 30m | long | 11:43 | 0.274% | stop | -1.00 |

**Three winners, three losers. Gross +1.50R.** At a 1.5R target the break-even
hit rate is 40%; these went 50%, which is why the gross is positive -- by 1.5R,
on six trades, in one session.

After costs it reverses, because the stops are fractions of a percent wide and
the cost is charged against the risk:

| Round trip | Total | Per trade |
| :--- | ---: | ---: |
| 0 bps | +1.50R | +0.25R |
| 6.4 bps | -2.62R | -0.44R |
| 64 bps | -39.66R | -6.61R |

At 64 bps a single trade pays 2.3R to 14.5R in cost depending on how tight its
stop is. No entry rule survives that, and the number stops being about the
filter. So the answer to "is wrong direction filtering winners or noise?" is:
**today it filtered neither. It filtered a coin flip, and after a realistic
cost it filtered a small loss.** The bias gate was right today, but for a
reason the gate does not know -- not because it read the market, but because
the trades it blocked were too tight to pay for themselves.

## What this sample proves: not enough to change anything

Six trades, one session, one bias direction, one regime. That is an anecdote
with a table around it. It cannot distinguish "the bias gate helps" from "the
bias gate was lucky on a Monday", and it certainly cannot justify touching a
rule that is working as written.

The bar for **proposing** a rule change, stated now so it cannot move later:

* at least **20 wrong-direction skips that actually triggered**, over at least
  **10 sessions**;
* their realised result at 6.4 bps clearly away from the 40% break-even hit
  rate -- below 25% or above 55%;
* the confidence interval on the net-R delta excluding zero;
* and the same pattern present in more than one market and more than one bias
  direction.

Until all four hold, the finding is "insufficient sample" and the rules stay as
they are.

## The other finding, which is not about direction

The only two setups that agreed with the bias all session were QQQ shorts at
0.247% and 0.177% risk -- both refused by the 0.25% stop floor. On a day with a
clean, unchanging bias, the floor, not the bias, is what bound. That is worth
watching in the log: if the floor keeps refusing the only direction-consistent
setups, the floor is the constraint to examine, still on evidence and still
without touching the rules.

## How it is used from here

* **Today:** this report, rebuilt from bars because the log did not exist yet.
* **Tomorrow onward:** `paper/nitro_skips.jsonl` fills during the 14:20 UTC
  session and is committed by the lane's own workflow (`git add state logs
  paper` already covers it).
* **After each session:**

      python research/nitro_skip_review.py --day YYYY-MM-DD

  It prints the ledger, the graded refusals, and the cost table; the JSON goes
  to `research/results/nitro_skip_review.json`.

Nothing in either piece can place an order, size a position, or reach a broker.
`ALLOW_LIVE`, the guard and every lane are untouched.


## Cost re-baselined (2026-12-07)

The 64 bps round trip used throughout this report was never measured against
Alpaca. The measured figure is 4 bps; see `research/results/report_venue_cost.md`
for the sources, the arithmetic and the full sweep at 1/2/4/6/10/64 bps. At 4 bps
today's six triggered-while-refused setups were -1.07R in total, not -39.66R, and
at 2 bps they were +0.22R. Nothing else in this report changes.
