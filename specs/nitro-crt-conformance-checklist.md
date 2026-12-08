# Nitro CRT — conformance checklist (one line per auditable rule)

Source: "Nitro Trades (Mike Babayan) — CRT Strategy: Complete Breakdown for a
Trading Bot" (artifact 01a25049), sections 5-12 and 18. Each rule below is written
so it can be pointed at code and marked MATCH / DIFFERS / MISSING.

## A. Levels and bias (doc sec 5, 18.3)

- A1 Pivot highs and pivot lows are marked on the 1H chart only ("last candle before a large directional move").
- A2 A pivot is confirmed only after k = 2-3 bars close (no lookahead; never use a forming bar).
- A3 A pivot level stays valid until price breaks it; once broken it is deleted and a new pivot is marked.
- A4 The most recent closed 1H candle's high and low, wick to wick, are tracked as the nearest liquidity pocket and are the CRT range candle on the 1H setup tier.
- A5 Bias is decided by which level gets swept and how price reacts - never by "higher highs / higher lows".
- A6 Sweep of the 1H low + strong bullish rejection -> BULL (long CRTs only).
- A7 Sweep of the 1H high + hard rejection + close back below -> BEAR (short CRTs only).
- A8 A sweep of a key level or tap of a 1H order block with rejection may FLIP the bias against the visible trend.
- A9 Price between the marked pivot high and low with no sweep -> NONE.
- A10 Fresh all-time high with no untapped level above -> NONE (and no shorts into it before the break).
- A11 Rejection strength = |open-close| / (high-low) of the reacting 1H bar, threshold start 0.55 (test 0.45-0.70). A close above a swept high WITHOUT rejection is acceptance/breakout -> NONE, not BULL.
- A12 Bias state is BULL | BEAR | NONE, recomputed on each closed 1H bar.
- A13 NONE needs its own policy switch: skip the day (default advice) vs take the first CRT either direction at reduced grade; capped.

## B. CRT pattern (doc sec 6, 18.3)

- B1 C1 = the most recent CLOSED setup-timeframe bar; its wick-to-wick high/low define the range. A forming bar is never used.
- B2 Bullish: C2 trades below C1's low (wick counts, equal counts) AND C2's body closes back above C1's low (inside the range).
- B3 Bearish: C2 trades above C1's high AND C2's body closes back below C1's high (inside).
- B4 Invalid: C2 closes OUTSIDE C1's range (breakout, not a sweep).
- B5 Invalid: C2 sweeps BOTH extremes (indecision/chop). Guard c2.high < c1.high for longs, c2.low > c1.low for shorts.
- B6 C3 = first bar after C2. Entry must trigger during C3; if only C4 breaks the level, the setup is skipped.
- B7 Direction filter: a long only when bias BULL (or NONE under the policy), a short only when bias BEAR (or NONE).
- B8 Setup timeframes are 15m, 30m and 1H. Take whichever forms first; if several form together, take the lowest timeframe / tightest range.

## C. Entry (doc sec 7, 18.3)

- C1 Entry trigger is the break of C2's OPPOSITE extreme (long: C2 high; short: C2 low), read on the 1-minute chart.
- C2 Direct-break style (enter on first break) is supported.
- C3 Rebreak style supported: first break, pullback of any size, then a second break of the same level - one retry maximum.
- C4 Style choice is explicit: choppy 1m -> rebreak; clean 1m -> direct break.
- C5 A pending entry that is not triggered within candle 3 is cancelled (no stale orders).

## D. Stop, target, sizing (doc sec 8, 12, 18.3)

- D1 Target is set FIRST: TP = C1's opposite extreme (wick to wick) - long: C1 high, short: C1 low.
- D2 Stop is then derived so the trade is exactly 1.5R: SL = entry -/+ (|TP - entry| / 1.5). The stop is NOT placed structurally beyond C2's wick (a structural-stop variant may be tested, but only as a separate, labelled mode).
- D3 Risk is a fixed dollar amount per trade, converted to size: contracts = floor(risk$ / (risk_points * point_value)); never bump up to the broker minimum lot.
- D4 Minimum-stop guard: a stop tighter than ~8 ticks (MNQ) / the 0.25% floor in R-space is skipped, because slippage would dominate a 1.5R trade.
- D5 Size < 1 unit after the floor -> skip the trade.
- D6 A maximum size cap exists and is enforced.
- D7 Size varies with range width (tight range larger, wide range smaller) as an emergent result of D3 - never a fixed lot regardless of range.

## E. Trade count and day control (doc sec 6.3, 12.2)

- E1 Cap of 1-2 entries per instrument per session (never more than 2); 3 only if explicitly enabled and tested.
- E2 Only the FIRST CRT of the session that agrees with the bias is taken (a second only if explicitly enabled and A+).
- E3 After a loss, no re-entry unless a fresh A+ setup; the bot holds to the cap rather than chasing.
- E4 "Green or red, you're done for the day" - the cap is enforced on results, not on mood.
- E5 An end-of-session flat rule exists (position closed, orders cancelled) and is enforced.

## F. Sessions and time filters (doc sec 9, 10)

- F1 New York window 09:30-12:00 ET; hard flat/cutoff by ~13:00 ET.
- F2 Asian window 19:00/20:00-22:00 ET, flat at window end (the bot must run overnight for this).
- F3 Out-of-window time is a HARD gate: no new entries at all.
- F4 London 04:00-09:00 ET is optional and off by default.
- F5 No-news Monday is skipped by default; a Monday with a red-folder catalyst is tradeable.
- F6 FOMC day is skipped unless the setup is perfect (default: skip).
- F7 US market holidays and half-days are skipped.
- F8 A week with no red-folder news implies chop - a documented expectation/flag, not a silent assumption.

## G. Quality filters (doc sec 11, 18.4)

- G1 Chop proxy exists on 1-minute data: wick_ratio = mean((high-low)-|close-open|)/mean(high-low) over ~20 bars; body_ratio = mean(|close-open|/(high-low)) over ~20 bars; flip_rate = sign changes over ~30 bars.
- G2 Reject new entries when wick_ratio > 0.65 AND body_ratio < 0.35 (thresholds configurable).
- G3 Order-block rule: never take a trade INTO a zone that has already rejected price repeatedly (trade away from it).
- G4 A+ confluence upgrade logic exists (1H level / order block / repeated rejection), and the non-confluent version is at least identifiable in the logs.
- G5 Instrument selection (MNQ/MES/MGC = one cleanest) is acknowledged as a separate, later problem - single instrument first, no fake multi-instrument claim.

## H. Risk-of-ruin and operational rules (doc sec 12, 18.5-18.6)

- H1 Kill criteria encoded: profit factor < 1.15 after double costs -> do not deploy; max drawdown > 15R -> stop and diagnose.
- H2 Costs modelled explicitly (spread/commission + slippage per side), with a doubled-cost stress run.
- H3 Live-vs-backtest divergence check: if results drift beyond modelled slippage within 50 trades, stop and diagnose.
- H4 Every skipped setup is logged with its reason (bias, session, day, chop, B4/B5, B6, D4, cap). Tuning without this is impossible.
- H5 Every decision is journalled and the journal is keyed so a re-run cannot duplicate an order.
- H6 No rule is tightened or loosened silently to make a test pass or to fit a broker constraint; any such deviation must be reported as a deviation, with numbers.

## Deviation log (documented departures from the doc, allowed and must stay labelled)

- V1 Account/venue: Pepperstone cTrader demo 5385798, US100 (CFD) instead of CME MNQ futures. Point value and spread differ; R is preserved by dollar-risk sizing.
- V2 Risk per trade: 0.25% of equity floor instead of $750 on $50K (recorded decision, revisit on evidence).
- V3 Data before KYC: NQ=F proxy bars feed the paper book; the line must say it is a proxy and that no order was sent.
- V4 Stop floor 0.25% substituted for MIN_STOP_TICKS in R-space; it must still refuse a trade rather than bump size.
