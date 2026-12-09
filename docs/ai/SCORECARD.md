Live scorecard sheet: "Scorecard — Mr Reineke", https://docs.google.com/spreadsheets/d/1ItZAPnfD1OI6PQ9QO_DfL3L3tMjGnVqIo9PfyAqZVyM/edit — tabs Trades, Tasks, Weeks.

# Scorecard — proof that it got better, not just louder

## A. Bot trades (one row per trade, from the daily summary)
Columns: date | session | symbol | side | entry | exit | R | result | setup grade | reason closed | what the market did after | lesson
Fill from state/nitro_crt.json and paper/summary.txt. No trade = one row with "no trade" and the reason.
Weekly: win rate, average R, total R, worst trade, count of skipped setups that would have won.
A change to the strategy stays only if it lifts average R and does not make the worst case worse.

## B. Tasks (one row per big task)
Columns: date | task | chat | done as asked (1-5) | proof | rework needed (yes/no) | one line why
Proof is a test, a log line, a screenshot or a number. "Looked right" scores 2 at most.

## C. Weekly numbers, last 4 weeks
- average R per trade
- trades taken vs skipped
- tasks scored 4+ out of total tasks
- corrections logged in core/LESSONS.md

Trend up = keep the method. Flat or down for two weeks = change the method (canon rule 4).
