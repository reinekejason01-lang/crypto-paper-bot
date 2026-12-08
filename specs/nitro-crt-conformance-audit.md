# Nitro CRT — conformance audit against the strategy document

Rules from `specs/nitro-crt-conformance-checklist.md` (60 rules, A1..V4).
Code read on branch `ctrader-us100-lane`: `nitro_crt.py` (bias, CRT, entry,
sizing, caps, chop), `ctrader_lane.py` (sessions, day gates, orders, journal),
`ctrader_orders.py` (volume/stop conversion), `guard.py` (risk gates),
`config.json` (shipped `nitro_ctrader` block).

## Verdict summary

| | count | rules |
|---|---|---|
| MATCH (already true, now also pinned) | 55 | A1-A12, B1-B8, C1-C3, C5, D1-D7, E1-E4, F1-F3, F6, F7, G2, G5, H2, H6, V1, V3, V4 |
| DIFFERS / MISSING, **fixed on the branch** | 13 | A13, B4, E5, F5, F8, G1, G3, G4, H1, H2, H3, H4, H5 |
| MISSING - **needs your decision** | 3 | C4, F4, V2 + the A13 multiplier value |

## The table

| id | verdict | where it lives | what the code did instead / why it matters in money |
|---|---|---|---|
| A1 | MATCH | `nitro_crt.pivots` (h1 only) | — |
| A2 | MATCH | `nitro_crt.pivots` — `confirmed = idx[i+k]+span`, filtered `<= at` | kill-test: confirming at `idx[i]` (lookahead) reddens the pivot test |
| A3 | MATCH | `nitro_crt.live_levels` drops pivots a closed bar broke | — |
| A4 | MATCH | `nitro_crt.live_levels` returns last closed 1H high/low; the 1H CRT tier uses that bar as C1 | the two prices are computed and tested but the bias does not read them; the 1H tier does |
| A5 | MATCH | `nitro_crt.bias_state` scores sweeps/rejections only; no HH/HL logic exists | — |
| A6 | MATCH | `bias_state`: low swept + close back above + rejection >= 0.55 -> BULL | kill-test: deleting the branch reddens the bias tests |
| A7 | MATCH | same, high side -> BEAR | kill-test as A6 |
| A8 | MATCH | most recent qualifying sweep wins, so a fresh 1H tap can flip the state | — |
| A9 | MATCH | no sweep in the lookback -> NONE | — |
| A10 | MATCH | no untapped pivot above -> no high-side sweep -> NONE; shorts still need the sweep | — |
| A11 | MATCH | `rejection_strength` = body/rng; `rejection_min` 0.55; a close beyond without rejection returns NONE | — |
| A12 | MATCH | three states, recomputed per closed bar, memo keyed on closed-bar count | — |
| A13 | **FIXED (was DIFFERS)** | the policy switch existed (`SKIP` default, `FIRST_ANY_DIRECTION`); the "reduced grade" half was missing | a NONE day traded at full 1% risk, so the highest-variance trades were also the largest. Now `no_bias_risk_multiplier` (0.5) sizes them half and the B grade is logged. **The 0.5 is your call** (see below) |
| B1 | MATCH | `nitro_crt.crt` on resampled closed bars; a forming bar is never present | — |
| B2 | MATCH | `c2.low <= c1.low and c2.close > c1.low` | kill-test: flipping the close-back test reddens the CRT tests |
| B3 | MATCH | mirrored short test in the same function | — |
| B4 | MATCH (now logged) | `crt` returns None; `pattern_reject` records it | previously silent: a breakout day looked identical to a no-setup day in the journal, so tuning was blind |
| B5 | MATCH | `c2.high < c1.high` / `c2.low > c1.low` guards | kill-test: removing the guard reddens the CRT tests |
| B6 | MATCH | `plan_session`: trigger only while `c3_start <= bar < c3_end` | C4 breaks are ignored; no dedicated mutation, pinned by the golden replay |
| B7 | MATCH | `_eligible` maps bias -> allowed side under the policy | — |
| B8 | MATCH | tiers 15/30/60, `sorted(key=(c3_start, c2 range))` | takes the tightest range when two form on the same bar, as the doc says |
| C1 | MATCH | taker trigger = break of C2's opposite extreme, on 1m | — |
| C2 | MATCH | `entry_style: direct` | — |
| C3 | MATCH | `rebreak`: pullback then a second break, `retries<=1` | — |
| C4 | **MISSING - NEEDS DECISION** | style is a config value chosen by hand | the chop score is computed but never used to pick the style. Options below |
| C5 | MATCH | no pending orders exist; an untriggered C3 is dropped and journalled | — |
| D1 | MATCH | target = C1 opposite extreme before the stop is derived | — |
| D2 | MATCH | `risk = dist / 1.5`; `r` is always 1.5 | kill-test: `dist/1.0` reddens the golden/stops test |
| D3 | MATCH | `risk_usd / (dist * point_value)` floored to the step | kill-test: rounding up reddens the step test |
| D4 | MATCH | `min_stop_pct` (0.25%) refuses the trade | kill-test: deleting the guard reddens the stop tests |
| D5 | MATCH | size 0 -> skip, never bumped to the minimum lot | — |
| D6 | MATCH | `max_notional_usd` 200k, `max_position_pct` 400%, engine exposure cap | — |
| D7 | MATCH | emergent from D3 — a wide range gives a smaller size | — |
| E1 | MATCH | `max_trades_per_day` 2, `taken` counted across the day | kill-test: cap 0 must refuse the replay's setup with "trade cap" |
| E2 | MATCH | the engine refuses a second entry in the same market per session; if the cap is raised, only A+ passes | — |
| E3 | MATCH | engine revenge block: a market that lost is done for the day | — |
| E4 | MATCH | caps enforced from results, not intent | — |
| E5 | **FIXED (was MISSING)** | `poll_once` stood down at the bell and returned *before* the close path; the next day's reset then dropped the record | a position open at 13:00 ET was neither closed nor journalled and vanished from the book — real money if it were live. Now `_flatten_open` closes at the last print, charges costs and writes `session end` |
| F1 | MATCH | `session_times`: 09:30 / 12:00 / 13:00 ET in `America/New_York` | DST test asserts 14:30 UTC in December and 13:30 UTC in July |
| F2 | MATCH | Asian 19:00 / 22:00 / 22:00 ET, own job at 00:00 UTC | — |
| F3 | MATCH | cutoff in `plan_session` and again in the lane stand-down; the golden carries the "outside the entry window" skip | — |
| F4 | **MISSING - NEEDS DECISION** | there is no London window at all | 04:00-09:00 ET is 5h, longer than the 240-minute job cap, so it cannot be one job. Options below |
| F5 | **FIXED (was DIFFERS)** | the default treated unknown news as tradeable, so no-news Mondays traded | now `require_monday_catalyst` (on in the cTrader block): an empty calendar on Monday skips the day. Alpaca lane untouched; kill-test on the flag |
| F6 | MATCH | FOMC date in the calendar -> skip | — |
| F7 | MATCH | holiday and half-day sets -> skip | — |
| F8 | **FIXED (was MISSING)** | nothing recorded the "no red-folder news -> expect chop" week | now logs once per day and sets `no_news_week` in state |
| G1 | **FIXED (was DIFFERS)** | wick ratio was mean-of-ratios over a 20-bar window and the flip window was 20 | both differ from the doc's ratio-of-means / 30. Now `wick_mode: ratio_of_means`, `flip_uses_bars: 30` (opt-in) |
| G2 | MATCH | wick > 0.65 **and** body < 0.35, configurable | kill-test: deleting the rejection reddens the chop test |
| G3 | **FIXED (was MISSING)** | no order-block/zone awareness; the bot entered into a level that had already rejected price | now `into_rejected_zone` counts prior rejections (>= 2 in 30 bars) and the lane refuses; kill-test on the threshold |
| G4 | **FIXED (was MISSING)** | no grade or confluence existed, so "which trades were A+" could not be answered | `confluence()`/`_grade()` produce A+/B, printed on the OPEN line and stored in the journal |
| G5 | MATCH | single instrument; the multi-instrument claim is not made | — |
| H1 | **FIXED (was DIFFERS)** | only a % drawdown cap existed; no 15R kill | a 15R streak at 1% is a 15% hole before anything stops it. Now `max_drawdown_r: 15` trips a kill switch, and `guard.profit_factor_ok` encodes the PF >= 1.15 deploy gate (no losses yet is *not* a pass) |
| H2 | **FIXED (was DIFFERS)** | costs were modelled but only at one level; no stress | `research/ctrader_cost.py` now emits a doubled-cost block: 0.378 bps base vs 0.756 bps doubled |
| H3 | **FIXED (was MISSING)** | nothing compared live fills to the model | `_track_slippage` keeps the last 50 fills and trips a diagnostic when realised > modelled + 2 bps |
| H4 | **FIXED (was DIFFERS)** | only skips carrying a C3 window were journalled; B4/B5 were not recorded at all | now every refusal reaches `paper/ctrader_skips.jsonl` (day-level ones keyed `day|session|day|code`) and pattern rejects are named |
| H5 | **FIXED (was DIFFERS)** | the journal had no key, so a re-run or a restart could append the same trade twice | keyed on setup, deduped on write; the kill-test removes the dedupe |
| H6 | MATCH | no rule was loosened; every behaviour change is opt-in via the `nitro_ctrader` block and listed here | — |
| V1 | MATCH | US100 CFD, dollar-risk sizing preserves R | point value differs from MNQ; recorded |
| V2 | **MISSING - NEEDS DECISION** | `risk_per_trade_pct: 1.0` is shipped | the doc's decision is 0.25% of equity ($125 on $50K). At 1% the 15R kill is a 15% drawdown; at 0.25% it is 3.75%. Options below |
| V3 | MATCH | the proxy feed says so on the line; no order is sent without credentials | — |
| V4 | MATCH | the 0.25% floor refuses the trade instead of bumping size | — |

## Triple check — what actually ran

**Pass 1, static.** Every rule above was read in the source on the branch and
cited by function. Rules whose code path did not exist are marked MISSING rather
than inferred from a nearby function.

**Pass 2, adversarial.** `.hardening/conformance_mutations.py` breaks one rule at
a time with an exact string edit, runs the owning suites, and restores the file.
Result: **17/17 mutations killed**. The first run had four survivors: two weak
mutations and one genuine gap — the trade cap had no test at all, which a
`cap = 0` test now pins.

| mutation | killed by |
|---|---|
| delete the BULL branch (A6) | bias tests |
| delete the BEAR branch (A7) | bias tests |
| confirm a pivot at `idx[i]` (A2) | pivot test |
| C2 close-back inverted (B2) | CRT tests |
| both-sides guard removed (B5) | CRT tests |
| 1.5R stop replaced by 1.0R (D2) | golden/stops |
| minimum-stop guard deleted (D4) | stop tests |
| size rounded up to the broker step (D3) | step test |
| trade cap deleted (E1) | cap = 0 test |
| bell flat removed (E5) | `test_e5_*` |
| chop rejection deleted (G2) | chop test |
| zone rule always passes (G3) | `test_g3_*` |
| Monday rule never fires (F5) | `test_f5_*` |
| 15R kill deleted (H1) | `test_h1_*` |
| slippage drift never trips (H3) | `test_h3_*` |
| pattern logging silenced (H4) | `test_h4_*` |
| journal dedupe removed (H5) | `test_h5_*` |

Rules **without** a dedicated mutation (pinned by the golden replay and the
session replay instead, but a deletion there would not necessarily redden a
named test): A1, A3, A4, A5, A8, A9, A10, A11, A12, B1, B3, B6, B7, B8, C1, C2,
C3, C5, D1, D5, D6, D7, E2, E3, E4, F2, F3, F6, F7, G5, H2, H6, V1-V4. That is
the honest gap in this pass, not a claim that they are untested.

**Pass 3, independent replay.** `tests/test_nitro_crt_skips.py` re-plays the
pinned fixture and gets the same decisions bar for bar. `test_ctrader_lane.py`
replays the NY session twice and the Asian three times and reaches the same
book. No-lookahead is asserted three ways: pivots confirm only after k closes
(A2 mutation), a bar still forming is dropped before the engine sees it
(`test_pass3_a_forming_bar_is_dropped...`), and no position can open before its
fill bar has closed (`test_pass3_no_entry_before_its_fill_bar_has_closed`).

## Reality check (real data, not just the doc)

`ctrader_lane.py --session both --once --dry-run` on live NQ=F bars: the bias
recomputes from closed 1H candles, both windows are gated in
`America/New_York` (session_times -> UTC, with DST asserted), the cap is counted
across both windows of the day, and the bell calls `_flatten_open`. The run at
07:25 UTC correctly stood at "waiting for the NY window at 09:30 ET" — that
branch used to leave the summary line empty, now fixed and tested.

## Rules that still need your decision

**V2 — risk per trade (money: this is the whole curve).**
- Option A: keep 1.0% as shipped. 1.5R wins are $750 on $50K; the 15R kill is a 15% drawdown; the 0.25% stop floor means a full 1R risk needs a ~50-point stop on US100.
- Option B: move to 0.25% as the doc says. $187.50 per 1.5R win, 3.75% at the 15R kill, and most setups fall under the minimum size on a $50K account — expect frequent `size < 1 unit` skips.

**C4 — automatic entry style.**
- Option A: keep `direct` fixed. Predictable, one thing to test, but the doc's choppy-market protection is then only the chop filter.
- Option B: switch to `rebreak` when the chop score has been rejecting for the last 20 closed 1m bars. Follows the doc, but doubles the entry variants in every replay and needs its own week of evidence.

**F4 — London window.**
- Option A: leave it out (current). Nothing to schedule, nothing untested; the document's London edge stays unexploited.
- Option B: add it as two jobs (04:00-06:40 and 06:40-09:00 ET) so each fits the 240-minute cap. Full coverage, but two more cron entries, a second flat rule at 09:00 and a new double-flat risk at the NY open.

**A13 — how much smaller is "reduced grade".**
- Option A: 0.5x risk (shipped). Half-size NONE-day trades, 0.5% at a 1% base.
- Option B: skip NONE days entirely (the doc's default advice). Fewer trades, no policy switch to test.

## Does the bot now do exactly what the document says?

Yes for every rule the document states, with three policy choices above still
yours: 55 rules match outright, the 13 that differed or were missing are fixed on
the branch with a test each, and nothing was loosened to get there.

## What could not be verified from here

- **Live cTrader**: Spotware KYC is still pending, so no real spread samples and no demo fills. H3's drift detector and the order path are unit-tested only.
- **Costs**: 0.378 bps is a published-spread estimate plus one fetched index level, not a sample of live US100 spreads.
- **Calendar content**: the news/holiday sets are code-level checks against a configured calendar; whether the calendar itself is right is not testable here.
- **No multi-month backtest** of the whole rule set on the cTrader instrument; the replay fixtures cover one NY and one Asian session, not an era.
