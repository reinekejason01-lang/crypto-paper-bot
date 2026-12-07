"""The core lane: one broad index bought once a month, held, never sold.

This is the strategy the project's own measurements point to. Every rule-based
lane in this repo was walked forward against buying and holding an index and
lost (research/results/report_equity_lane.md: 6.32%/yr versus 11.06%/yr for SPY
over the same 23.5 years). research/results/report_index_core.md measures the
benchmark itself, including the monthly-buy version a person can actually run
from a phone.

What this module does
---------------------
It keeps a **paper** book of monthly purchases of one index ETF and marks it to
market. It is a ledger, not a broker client: it never constructs an Alpaca
client, never submits an order, and has no sell path at all. The real purchase,
when there is one, is made by the owner in their own brokerage account.

Rules (deliberately few, and all of them in `step`):

1. At most one buy per calendar month, keyed on the month string, so a re-run,
   a retried workflow or a late cron cannot buy twice.
2. The price is the last closed daily close, adjusted for dividends. A price
   older than `max_price_age_days` is refused rather than guessed.
3. Nothing is ever sold. There is no function here that can reduce `units`.
4. Costs are charged once, on the buy, at `cost_bps` per side.

The configuration is `config.json` -> `core`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

LEDGER = Path("state/core_ledger.json")
CSV_NAME = "paper/core_equity.csv"
SUMMARY = Path("paper/core.txt")

CORE_DEFAULTS = {
    "enabled": False,
    "ticker": "URTH",          # iShares MSCI World: 23 developed markets, one fund
    "monthly_usd": 250.0,
    "cost_bps": 5.0,
    "max_price_age_days": 7,
}

#: Keyless, free, no account. The same endpoint research/fetch_equity.py uses.
YAHOO = ("https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
         "?range=3mo&interval=1d&includeAdjustedClose=true")
UA = "Mozilla/5.0 (paper ledger; one request per day)"


class CoreError(RuntimeError):
    """The lane cannot act on trustworthy data, so it does nothing."""


def _params(cfg: dict) -> dict:
    p = dict(CORE_DEFAULTS)
    p.update(cfg.get("core") or {})
    try:
        p["monthly_usd"] = float(p["monthly_usd"])
        p["cost_bps"] = float(p["cost_bps"])
        p["max_price_age_days"] = int(p["max_price_age_days"])
    except (TypeError, ValueError) as exc:
        raise CoreError(f"core config is not numeric: {exc}") from exc
    if not (0.0 < p["monthly_usd"] <= 100_000.0):
        raise CoreError(f"core.monthly_usd must be above 0 and at most 100000, "
                        f"got {p['monthly_usd']}")
    if not (0.0 <= p["cost_bps"] <= 100.0):
        raise CoreError(f"core.cost_bps must be between 0 and 100, got {p['cost_bps']}")
    if not str(p["ticker"]).strip():
        raise CoreError("core.ticker is empty")
    return p


# --------------------------------------------------------------------------- #
# LEDGER
# --------------------------------------------------------------------------- #

def _empty() -> dict:
    return {"version": 1, "ticker": None, "monthly_usd": None, "units": 0.0,
            "paid_in": 0.0, "buys": 0, "last_buy_month": None, "last_buy_day": None,
            "last_price": None, "last_price_day": None, "marks": []}


def load_ledger(path: str | Path = LEDGER) -> dict:
    p = Path(path)
    if not p.exists():
        return _empty()
    try:
        raw = json.loads(p.read_text())
    except (OSError, ValueError) as exc:
        raise CoreError(f"core ledger unreadable ({type(exc).__name__})") from exc
    if not isinstance(raw, dict):
        raise CoreError("core ledger is not an object")
    st = _empty()
    st.update(raw)
    for key in ("units", "paid_in", "buys"):
        try:
            st[key] = float(st[key]) if key != "buys" else int(st[key])
        except (TypeError, ValueError) as exc:
            raise CoreError(f"core ledger field {key} is not a number") from exc
    if st["units"] < 0 or st["paid_in"] < 0 or st["buys"] < 0:
        raise CoreError("core ledger has a negative quantity -- refusing to use it")
    return st


def save_ledger(st: dict, path: str | Path = LEDGER) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(st, indent=2, sort_keys=True, default=str) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, p)


def month_of(day: date | str) -> str:
    d = day if isinstance(day, date) else date.fromisoformat(str(day)[:10])
    return f"{d.year:04d}-{d.month:02d}"


def is_due(st: dict, today: date | str) -> bool:
    """True when this calendar month has no recorded buy yet."""
    return st.get("last_buy_month") != month_of(today)


def buy(st: dict, price: float, usd: float, cost_bps: float, ticker: str,
        day: date | str) -> dict:
    """Apply one purchase to `st` in place. Refuses nonsense instead of guessing."""
    day_s = (day if isinstance(day, str) else day.isoformat())[:10]
    if not is_due(st, day_s):
        raise CoreError(f"already bought in {month_of(day_s)}")
    if not (price == price) or price <= 0:
        raise CoreError(f"refusing a non-positive price {price!r}")
    if st["paid_in"] and st.get("ticker") and st["ticker"] != ticker:
        raise CoreError(f"ledger holds {st['ticker']}, config says {ticker} -- "
                        f"changing the fund is an owner decision, not a scheduled one")
    fee = usd * cost_bps / 10_000.0
    units = (usd - fee) / price
    st["units"] = round(float(st["units"]) + units, 8)
    st["paid_in"] = round(float(st["paid_in"]) + usd, 2)
    st["buys"] = int(st["buys"]) + 1
    st["ticker"] = ticker
    st["monthly_usd"] = round(usd, 2)
    st["last_buy_month"] = month_of(day_s)
    st["last_buy_day"] = day_s
    st["last_price"] = round(float(price), 4)
    st["last_price_day"] = day_s
    return {"action": "bought", "day": day_s, "ticker": ticker, "price": round(float(price), 4),
            "usd": round(usd, 2), "fee": round(fee, 2), "units": round(units, 8),
            "total_units": st["units"], "paid_in": st["paid_in"], "buys": st["buys"]}


def mark(st: dict, price: float | None, day: date | str) -> None:
    """Record the latest price so the paper value is not stale. Never trades."""
    if price is None or price != price or price <= 0:
        return
    st["last_price"] = round(float(price), 4)
    st["last_price_day"] = (day if isinstance(day, str) else day.isoformat())[:10]
    st.setdefault("marks", []).append({"day": st["last_price_day"],
                                       "price": st["last_price"]})
    st["marks"] = st["marks"][-400:]


def stats(st: dict) -> dict:
    """Paper numbers for the phone line. Value uses the last known price."""
    units, paid = float(st.get("units") or 0.0), float(st.get("paid_in") or 0.0)
    price = st.get("last_price")
    value = units * float(price) if price else None
    gain = (value / paid - 1.0) * 100.0 if value is not None and paid > 0 else None
    return {"buys": int(st.get("buys") or 0), "units": round(units, 6),
            "paid_in": round(paid, 2),
            "value": round(value, 2) if value is not None else None,
            "gain_pct": round(gain, 2) if gain is not None else None,
            "ticker": st.get("ticker"),
            "last_buy_month": st.get("last_buy_month"),
            "last_price_day": st.get("last_price_day")}


# --------------------------------------------------------------------------- #
# PRICE
# --------------------------------------------------------------------------- #

def yahoo_close(ticker: str, timeout: int = 30, attempts: int = 3) -> tuple[str, float]:
    """Last closed daily adjusted close, as (YYYY-MM-DD, price).

    `adjclose` is used because it is total return: dividends are part of what the
    backtest measured, so leaving them out here would quietly understate it.
    """
    url = YAHOO.format(ticker=ticker)
    last: Exception | None = None
    for attempt in range(max(1, attempts)):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                payload = json.loads(r.read().decode())
            break
        except Exception as exc:                                  # noqa: BLE001
            last = exc
            if attempt < attempts - 1:
                time.sleep(1.5 * (attempt + 1))
    else:
        raise CoreError(f"{ticker}: price fetch failed: {last}")

    try:
        res = payload["chart"]["result"][0]
        ts = res["timestamp"]
        adj = res["indicators"]["adjclose"][0]["adjclose"]
    except (KeyError, IndexError, TypeError) as exc:
        raise CoreError(f"{ticker}: unexpected payload ({type(exc).__name__})") from exc
    pairs = [(t, p) for t, p in zip(ts, adj) if p is not None]
    if not pairs:
        raise CoreError(f"{ticker}: no usable price in the payload")
    t, price = pairs[-1]
    day = datetime.fromtimestamp(int(t), tz=timezone.utc).date().isoformat()
    if price != price or price <= 0:
        raise CoreError(f"{ticker}: bad last price {price!r}")
    return day, float(price)


# --------------------------------------------------------------------------- #
# STEP
# --------------------------------------------------------------------------- #

def step(cfg: dict, log, today: date | None = None, ledger_path: str | Path = LEDGER,
         price_source=None, record=None, record_path: str | Path | None = None) -> dict:
    """One core-lane pass. Buys at most once a month; never sells.

    `price_source(ticker) -> (day, price)` and `record(path, day, row)` are
    injectable so tests never touch the network or the filesystem layout.
    """
    p = _params(cfg)
    if not p["enabled"]:
        log("CORE: disabled in config -- skipped")
        return {"action": "disabled"}
    today = today or date.today()
    source = price_source or yahoo_close
    st = load_ledger(ledger_path)
    due = is_due(st, today)
    # The workflow runs every 10 minutes; one price request a day is plenty, and
    # hammering a free endpoint is how a free endpoint starts refusing.
    if not due and st.get("last_price_day") == today.isoformat():
        return {"action": "noop", "due": False, "stats": stats(st)}

    price = None
    day = None
    try:
        day, price = source(p["ticker"])
    except Exception as exc:                                   # noqa: BLE001
        log(f"CORE DATA ERROR {p['ticker']}: {str(exc)[:80]}")
        if due:
            # A missed monthly buy is a real event, so the run goes red on it.
            log.failures.append("core:data")
            return {"action": "error", "due": True}
        return {"action": "mark_skipped", "due": False}

    age = (today - datetime.fromisoformat(day).date()).days
    if age > p["max_price_age_days"]:
        log(f"CORE: last {p['ticker']} close is {age} days old (limit "
            f"{p['max_price_age_days']}) -- not buying on a stale price")
        if due:
            log.failures.append("core:stale")
            return {"action": "stale", "due": True, "price_day": day}
        return {"action": "mark_skipped", "due": False}

    out: dict = {"action": "marked", "due": due, "price": round(float(price), 4),
                 "price_day": day}
    if due:
        try:
            out.update(buy(st, price, p["monthly_usd"], p["cost_bps"], p["ticker"], today))
        except CoreError as exc:
            log(f"CORE refused: {exc}")
            log.failures.append("core:refused")
            return {"action": "refused", "due": True}
        # The buy already stamped the price; no second mark needed.
        out["action"] = "bought"
    else:
        mark(st, price, today)

    save_ledger(st, ledger_path)
    s = stats(st)
    if record is not None:
        path = Path(record_path or CSV_NAME)
        record(path, today.isoformat(),
               {"date": today.isoformat(), "equity": s["value"] or 0.0,
                "paid_in": s["paid_in"], "units": s["units"], "buys": s["buys"]})
    if due:
        log(f"CORE BUY {p['ticker']} ${p['monthly_usd']:,.2f} at {price:,.2f} "
            f"({day}) -> {st['units']:.4f} units, ${st['paid_in']:,.2f} paid in over "
            f"{st['buys']} month(s); paper ledger, no order sent")
    else:
        log(f"CORE {p['ticker']} ${s['value']:,.2f} on ${s['paid_in']:,.2f} paid in "
            f"({s['gain_pct']:+.2f}%), {s['buys']} buy(s), next buy next month; no order sent")
    out["stats"] = s
    return out


# --------------------------------------------------------------------------- #
# THE PHONE LINE AND THE DAILY JOB
# --------------------------------------------------------------------------- #

class CoreLog:
    """Tiny logger: stdout for the Actions page, one file, a failure list.

    Deliberately not the bot's Logger: this job handles no credentials, and it
    must not append to the trading lane's log file.
    """

    def __init__(self, path: str | Path = "logs/core.log"):
        self.path = Path(path)
        self.lines: list[str] = []
        self.failures: list[str] = []

    def __call__(self, msg: str) -> None:
        line = f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} {msg}"
        print(line, flush=True)
        self.lines.append(line)

    def flush(self) -> None:
        if not self.lines:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(self.lines) + "\n")


def summary_line(st: dict, today: date | None = None) -> str:
    """One line for the phone: what the plan holds, what you have paid in."""
    day = today or date.today()
    s = stats(st)
    if not s["buys"]:
        return f"{day} | CORE no buys yet | paper"
    tail = "BUY DUE" if is_due(st, day) else "next buy next month"
    return (f"{day} | CORE {s['buys']}x ${s['paid_in']:,.0f} in {s['gain_pct']:+.1f}% | "
            f"{s['ticker']} {s['units']:.3f} units | paper | {tail}")


def write_summary(st: dict, path: str | Path = SUMMARY, today: date | None = None) -> str:
    line = summary_line(st, today)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(line + "\n")
    return line


def main(argv: list[str] | None = None) -> int:
    """The daily job. No Alpaca keys, no broker client, no order path."""
    ap = argparse.ArgumentParser(description="Monthly index core lane (paper ledger)")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--today", default=None, help="ISO date; defaults to today")
    ap.add_argument("--ledger", default=str(LEDGER))
    ap.add_argument("--summary", default=str(SUMMARY))
    args = ap.parse_args(argv)

    import bot  # local import: bot.py imports this module

    log = CoreLog()
    try:
        cfg = bot.load_config(args.config, require_keys=False)
    except SystemExit as exc:
        log(f"CORE CONFIG ERROR: {exc}")
        log.flush()
        return 2

    today = date.fromisoformat(args.today) if args.today else date.today()
    try:
        step(cfg, log, today=today, ledger_path=args.ledger, record=bot._record_daily)
    except Exception as exc:                                   # noqa: BLE001
        log(f"CORE ERROR: {type(exc).__name__}: {exc}")
        log.failures.append("core:crash")
    finally:
        try:
            write_summary(load_ledger(args.ledger), args.summary, today)
        except CoreError as exc:
            log(f"CORE: cannot write the phone line ({exc})")
        log.flush()
    return 1 if log.failures else 0


if __name__ == "__main__":
    sys.exit(main())
