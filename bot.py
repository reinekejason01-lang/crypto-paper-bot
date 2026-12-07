#!/usr/bin/env python3
"""
Free-forever crypto paper-trading bot for Alpaca.

    python bot.py            # one cycle: bars -> signal -> size -> order -> save state
    python bot.py --dry-run  # no keys, no orders: public data, prints what it WOULD do

Everything the bot needs lives in this one file so it can be set up from a
phone: upload bot.py, config.json, requirements.txt, and add ONE workflow file.

Design notes that matter
-----------------------
* Signals are computed on CLOSED 4h/1d bars only. The forming bar is dropped,
  so a run at 13:04 cannot peek at the bar that closes at 16:00.
* A signal decided at the close of bar i is acted on at the next bar's open,
  which is what the backtest does too.
* Crypto on Alpaca allows only market / limit / stop_limit orders -- no bracket
  or OCO -- so the protective stop is managed by the bot on every run, against
  the LIVE price, not the last bar close.
* State is a committed JSON file. It is both memory and the anti-double-order
  guard: the signal bar is marked processed BEFORE an order is sent, and a file
  lock stops two overlapping runs from both trading.

Secrets come from environment variables only (repo secrets in production).
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import numpy as np
import pandas as pd
import requests

import execution
import guard
import journal
import shadow

# --------------------------------------------------------------------------- #
# CONFIG
# --------------------------------------------------------------------------- #

BASE_URLS = {"paper": "https://paper-api.alpaca.markets", "live": "https://api.alpaca.markets"}
DATA_URL = "https://data.alpaca.markets"
COINBASE = "https://api.exchange.coinbase.com"
TRUTHY = {"1", "true", "yes", "on"}

DEFAULTS = {
    "mode": "paper",
    "strategy": "trend_ema",
    "params": {"fast": 12, "slow": 26, "trend_n": 200, "atr_n": 14, "stop_atr": 2.5},
    "symbols": ["BTC/USD", "ETH/USD"],
    "timeframe": "1Day",
    "lookback_bars": 400,
    "risk_per_trade_pct": 1.0,
    "max_position_pct": 25.0,
    "max_open_positions": 2,
    "min_notional_usd": 25.0,
    "daily_loss_limit_pct": 3.0,
    "max_bar_age_hours": 36,
}


class ConfigError(SystemExit):
    """Fatal, user-readable configuration problem."""


class StateError(RuntimeError):
    """The state file is unreadable, corrupt or from an unknown schema version.

    Raised instead of guessing. Trading on an unknown book is how an account
    ends up doubled up, so the caller must place no orders and exit non-zero.
    """


class HttpError(RuntimeError):
    """A request that could not be completed: transport failure or retryable status."""

    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


HTTP_TIMEOUT = 30
HTTP_ATTEMPTS = 3
RETRY_STATUSES = {429, 500, 502, 503, 504}


def request_with_retries(method: str, url: str, *, timeout: int = HTTP_TIMEOUT,
                         attempts: int = HTTP_ATTEMPTS, backoff: float = 0.5,
                         session: requests.Session | None = None,
                         **kwargs) -> requests.Response:
    """The single place where timeouts and retries live.

    Retries ONLY on 429/5xx and on transport timeouts/connection failures, with
    exponential backoff and jitter. A 4xx that is our own fault (bad key, bad
    symbol, malformed order) is returned at once: retrying it just burns the
    run and hides the real error.

    Returns the last response, including a 5xx once the retries are spent, so
    every caller keeps its existing status handling and error type.
    """
    last: requests.Response | Exception | None = None
    for attempt in range(max(1, attempts)):
        try:
            do = session.request if session is not None else requests.request
            r = do(method, url, timeout=timeout, **kwargs)
        except (requests.Timeout, requests.ConnectionError) as exc:
            last = exc
        except requests.RequestException as exc:
            raise HttpError(f"{method} {url} failed: {type(exc).__name__}: {exc}") from exc
        else:
            if r.status_code not in RETRY_STATUSES:
                return r
            last = r
        if attempt < attempts - 1:
            time.sleep(backoff * (2 ** attempt) * (1.0 + random.random() * 0.5))
    if isinstance(last, requests.Response):
        return last
    raise HttpError(f"{method} {url} failed after {attempts} attempts: {last}")


def _validate_config(cfg: dict) -> None:
    """Fail loudly at startup on a config the bot cannot trade safely.

    Does not touch `cfg` -- a valid config must behave exactly as before.
    """
    allowed = {"rotation"} | set(STRATEGIES)
    systems = cfg.get("systems", [cfg["strategy"]])
    if not isinstance(systems, list) or not systems:
        raise ConfigError("systems must be a non-empty list, e.g. [\"trend_ema\", \"rotation\"]")
    unknown = [str(s) for s in systems if str(s) not in allowed]
    if unknown:
        raise ConfigError(
            f"Unknown system(s) {unknown}; known systems are {sorted(allowed)}. "
            "Nothing was traded."
        )

    def num(name: str, lo: float, hi: float) -> float:
        try:
            val = float(cfg[name])
        except (KeyError, TypeError, ValueError):
            raise ConfigError(f"{name} must be a number, got {cfg.get(name)!r}")
        if not (lo < val <= hi):
            raise ConfigError(f"{name} must be greater than {lo} and at most {hi}, got {val}")
        return val

    num("risk_per_trade_pct", 0.0, 100.0)
    num("max_position_pct", 0.0, 100.0)
    num("daily_loss_limit_pct", 0.0, 100.0)
    num("max_bar_age_hours", 0.0, 24.0 * 30)
    try:
        if int(cfg["max_open_positions"]) < 1:
            raise ConfigError("max_open_positions must be at least 1")
        if int(cfg["lookback_bars"]) < 260:
            raise ConfigError("lookback_bars must be at least 260 (the long filter needs it)")
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, ConfigError):
            raise
        raise ConfigError(f"max_open_positions and lookback_bars must be whole numbers: {exc}")

    engine = cfg.get("engine")
    if engine is not None and not isinstance(engine, dict):
        raise ConfigError("engine must be a JSON object")
    flags = (engine or {}).get("strategies") or {}
    if not isinstance(flags, dict):
        raise ConfigError("engine.strategies must be a JSON object of rule: true/false")
    unknown_rules = [str(k) for k in flags if str(k) not in execution.RULE_NAMES]
    if unknown_rules:
        raise ConfigError(f"Unknown engine rule(s) {unknown_rules}; known rules are "
                          f"{list(execution.RULE_NAMES)}. Nothing was traded.")
    if sum(bool(v) for v in flags.values()) > 1:
        raise ConfigError("Enable at most one engine rule at a time. Nothing was traded.")
    for key, lo, hi in (("max_notional_usd", 0.0, 1e9),
                        ("max_exposure_pct", 0.0, 100.0),
                        ("weekly_loss_limit_pct", 0.0, 100.0),
                        ("cooldown_daily_loss_pct", 0.0, 100.0),
                        ("max_cost_pct_of_risk", 0.0, 100.0),
                        ("assumed_edge_bps", 0.0, 10_000.0)):
        if key in (engine or {}):
            try:
                val = float((engine or {})[key])
            except (TypeError, ValueError):
                raise ConfigError(f"engine.{key} must be a number")
            if not (lo <= val <= hi):
                raise ConfigError(f"engine.{key} must be between {lo} and {hi}, got {val}")

    params = cfg.get("params")
    if not isinstance(params, dict):
        raise ConfigError("params must be a JSON object, e.g. {\"fast\": 12, \"slow\": 26}")
    required = {"trend_ema": ("fast", "slow", "trend_n"),
                "donchian_vol": ("entry_n", "exit_n")}.get(cfg["strategy"], ())
    missing = [k for k in required if k not in params]
    if missing:
        raise ConfigError(f"strategy {cfg['strategy']!r} needs params {list(required)}; "
                          f"missing {missing}. Nothing was traded.")


def load_config(path: str | Path = "config.json", require_keys: bool = True) -> dict:
    cfg = dict(DEFAULTS)
    p = Path(path)
    if p.exists():
        cfg.update(json.loads(p.read_text()))

    mode = os.environ.get("BOT_MODE", cfg.get("mode", "paper")).strip().lower()
    if mode not in BASE_URLS:
        raise ConfigError(f"BOT_MODE must be 'paper' or 'live', got {mode!r}")
    if mode == "live" and os.environ.get("ALLOW_LIVE", "").strip().lower() not in TRUTHY:
        raise ConfigError(
            "Refusing to run live: live trading needs BOT_MODE=live AND ALLOW_LIVE=true. "
            "Nothing was traded."
        )
    cfg["mode"] = mode
    cfg["base_url"] = BASE_URLS[mode]

    key = os.environ.get("ALPACA_API_KEY_ID", "").strip()
    secret = os.environ.get("ALPACA_API_SECRET_KEY", "").strip()
    if require_keys and (not key or not secret):
        raise ConfigError(
            "Missing Alpaca credentials: set ALPACA_API_KEY_ID and ALPACA_API_SECRET_KEY "
            "as environment variables / repository secrets. Never put keys in a file."
        )
    cfg["api_key"] = key
    cfg["api_secret"] = secret

    if cfg["strategy"] not in STRATEGIES:
        raise ConfigError(f"Unknown strategy {cfg['strategy']!r}")
    if not cfg["symbols"]:
        raise ConfigError("No symbols configured")
    _validate_config(cfg)
    return cfg


def redact(cfg: dict) -> dict:
    return {k: v for k, v in cfg.items() if k not in ("api_key", "api_secret")}


# --------------------------------------------------------------------------- #
# INDICATORS (all causal: bar i uses bars <= i)
# --------------------------------------------------------------------------- #


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["close"].shift(1)
    return pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    """Wilder ATR."""
    return true_range(df).ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    """Wilder RSI."""
    delta = s.diff()
    up = delta.clip(lower=0.0)
    down = (-delta).clip(lower=0.0)
    au = up.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()
    ad = down.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()
    rs = au / ad.replace(0.0, np.nan)
    return (100.0 - 100.0 / (1.0 + rs)).fillna(50.0)


def adx(df: pd.DataFrame, n: int = 14) -> pd.Series:
    up_move, down_move = df["high"].diff(), -df["low"].diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    atr_n = true_range(df).ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()
    plus_di = 100.0 * pd.Series(plus_dm, index=df.index).ewm(
        alpha=1.0 / n, adjust=False, min_periods=n).mean() / atr_n.replace(0.0, np.nan)
    minus_di = 100.0 * pd.Series(minus_dm, index=df.index).ewm(
        alpha=1.0 / n, adjust=False, min_periods=n).mean() / atr_n.replace(0.0, np.nan)
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    return dx.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean().fillna(0.0)


def donchian(df: pd.DataFrame, n: int) -> tuple[pd.Series, pd.Series]:
    hi = df["high"].rolling(n, min_periods=n).max().shift(1)
    lo = df["low"].rolling(n, min_periods=n).min().shift(1)
    return hi, lo


def zscore(s: pd.Series, n: int) -> pd.Series:
    sd = s.rolling(n, min_periods=n).std(ddof=0)
    return (s - sma(s, n)) / sd.replace(0.0, np.nan)


def rolling_percentile(s: pd.Series, window: int) -> pd.Series:
    return s.rolling(window, min_periods=window).apply(lambda w: 100.0 * (w <= w[-1]).mean(), raw=True)


def pct_rank(s: pd.Series, window: int) -> pd.Series:
    """Fast percentile rank (0-100) via pandas' Cython rolling rank, for use on
    1h series where the pure-Python version above is too slow."""
    return s.rolling(window, min_periods=window).rank(pct=True) * 100.0


# --------------------------------------------------------------------------- #
# STRATEGIES (long only -- Alpaca crypto is spot)
# --------------------------------------------------------------------------- #


def _base(df: pd.DataFrame, atr_n: int) -> pd.DataFrame:
    d = df.copy()
    d["atr"] = atr(df, atr_n)
    d["want_long"] = 0
    return d


def trend_ema(df: pd.DataFrame, p: dict) -> pd.DataFrame:
    """Trend following: EMA(fast) above EMA(slow), only above the long EMA.

    Buys and holds while the trend is up, steps aside when it rolls over. Wins
    in sustained trends, bleeds in chop -- hence the low win rate and long holds.
    """
    d = _base(df, int(p.get("atr_n", 14)))
    ef, es = ema(d["close"], int(p["fast"])), ema(d["close"], int(p["slow"]))
    et = ema(d["close"], int(p["trend_n"]))
    d["want_long"] = ((d["close"] > et) & (ef > es)).astype(int)
    d["stop_atr"] = float(p.get("stop_atr", 2.5))
    return d


def range_mr(df: pd.DataFrame, p: dict) -> pd.DataFrame:
    """Mean reversion: buy stretched dips only when ADX says it is NOT trending.

    The opposite bet to trend_ema: wins in ranges, loses on real breakdowns.
    """
    d = _base(df, int(p.get("atr_n", 14)))
    n, z_entry = int(p.get("lookback", 48)), float(p.get("z_entry", 2.0))
    adx_max, time_stop = float(p.get("adx_max", 20.0)), int(p.get("time_stop", 12))
    z = zscore(d["close"], n).to_numpy()
    strength = adx(d, 14).to_numpy()
    uptrend = (d["close"] > sma(d["close"], int(p.get("trend_n", 300)))).to_numpy()
    want = np.zeros(len(d), dtype=int)
    in_pos, held = 0, 0
    for i in range(len(d)):
        if in_pos:
            held += 1
            if not np.isfinite(z[i]) or z[i] >= 0.0 or held >= time_stop:
                in_pos, held = 0, 0
        elif np.isfinite(z[i]) and z[i] <= -z_entry and strength[i] < adx_max and uptrend[i]:
            in_pos, held = 1, 0
        want[i] = in_pos
    d["want_long"] = want
    d["stop_atr"] = float(p.get("stop_atr", 3.0))
    return d


def donchian_vol(df: pd.DataFrame, p: dict) -> pd.DataFrame:
    """Volatility-filtered breakout: break the prior N-bar high, but only when
    volatility is inside a sane band (too quiet = fakeouts, too wild = blowoffs).
    Exit on the M-bar low.
    """
    d = _base(df, int(p.get("atr_n", 14)))
    entry_n, exit_n = int(p["entry_n"]), int(p["exit_n"])
    hi, _ = donchian(d, entry_n)
    _, lo = donchian(d, exit_n)
    atr_pct = (d["atr"] / d["close"]).replace([np.inf, -np.inf], np.nan)
    vol_rank = rolling_percentile(atr_pct, 200)
    vol_ok = ((vol_rank >= float(p.get("vol_pct_lo", 25))) &
              (vol_rank <= float(p.get("vol_pct_hi", 92)))).to_numpy()
    trend_ok = (d["close"] > ema(d["close"], int(p.get("trend_n", 200)))).to_numpy()
    close, hh, ll = d["close"].to_numpy(), hi.to_numpy(), lo.to_numpy()
    want = np.zeros(len(d), dtype=int)
    in_pos = 0
    for i in range(len(d)):
        if not in_pos:
            if np.isfinite(hh[i]) and close[i] > hh[i] and vol_ok[i] and trend_ok[i]:
                in_pos = 1
        else:
            if (np.isfinite(ll[i]) and close[i] < ll[i]) or not trend_ok[i]:
                in_pos = 0
        want[i] = in_pos
    d["want_long"] = want
    d["stop_atr"] = float(p.get("stop_atr", 2.5))
    return d


STRATEGIES = {"trend_ema": trend_ema, "range_mr": range_mr, "donchian_vol": donchian_vol}


# --------------------------------------------------------------------------- #
# INCOME STRATEGIES (added for the swing/intraday study)
#
# These trade far more often than the daily trend system above. Each is one
# complete idea -- a reason to be long, a reason to get out, and a time stop --
# and each keeps the same contract as every other strategy: a causal
# `want_long` column plus an ATR multiplier for the stop.
# --------------------------------------------------------------------------- #


def pullback_ema(df: pd.DataFrame, p: dict) -> pd.DataFrame:
    """1) Buy the pullback inside an established uptrend.

    Setup: price is above its long EMA and the short EMA is above the slow one
    (a real uptrend, not a bounce). Trigger: price dips to the short EMA and
    closes back above it. Exit: closes back below the short EMA, or the time
    stop. This is the classic 'buy the dip in an uptrend' swing trade.
    """
    d = _base(df, int(p.get("atr_n", 14)))
    fast_n, slow_n = int(p.get("fast", 21)), int(p.get("slow", 55))
    trend_n, touch = int(p.get("trend_n", 200)), int(p.get("touch", 3))
    time_stop = int(p.get("time_stop", 24))
    d["stop_atr"] = float(p.get("stop_atr", 2.0))

    ef = ema(d["close"], fast_n)
    es = ema(d["close"], slow_n)
    et = ema(d["close"], trend_n)
    touched = (d["low"] <= ef).rolling(touch, min_periods=1).max().fillna(0).astype(bool)

    up = ((d["close"] > et) & (ef > es)).to_numpy()
    reclaim = (d["close"] > ef).to_numpy()
    below = (d["close"] < ef).to_numpy()
    tch = touched.to_numpy()

    want = np.zeros(len(d), dtype=int)
    in_pos, held = 0, 0
    for i in range(len(d)):
        if in_pos:
            held += 1
            if below[i] or held >= time_stop:
                in_pos, held = 0, 0
        elif up[i] and reclaim[i] and tch[i]:
            in_pos, held = 1, 0
        want[i] = in_pos
    d["want_long"] = want
    return d


def rsi2_trend(df: pd.DataFrame, p: dict) -> pd.DataFrame:
    """2) RSI(2) mean reversion, but only with the long trend.

    RSI(2) is almost a coin flip on any single bar, so a very low reading means
    'sold off hard in the last day or two'. Buy that, but only above the long
    EMA where dips have historically been bought back. Exit on the snapback
    (RSI > 60) or the time stop. High frequency, small edges, so costs matter
    enormously -- which is exactly what this study measures.
    """
    d = _base(df, int(p.get("atr_n", 14)))
    rsi_n = int(p.get("rsi_n", 2))
    entry, exit_rsi = float(p.get("rsi_entry", 10)), float(p.get("exit_rsi", 60))
    trend_n, time_stop = int(p.get("trend_n", 200)), int(p.get("time_stop", 6))
    d["stop_atr"] = float(p.get("stop_atr", 2.5))

    r = rsi(d["close"], rsi_n).to_numpy()
    et = ema(d["close"], trend_n).to_numpy()
    close = d["close"].to_numpy()

    want = np.zeros(len(d), dtype=int)
    in_pos, held = 0, 0
    for i in range(len(d)):
        if in_pos:
            held += 1
            if r[i] > exit_rsi or held >= time_stop:
                in_pos, held = 0, 0
        elif r[i] < entry and close[i] > et[i]:
            in_pos, held = 1, 0
        want[i] = in_pos
    d["want_long"] = want
    return d


def squeeze_breakout(df: pd.DataFrame, p: dict) -> pd.DataFrame:
    """3) Range breakout after volatility compression.

    When Bollinger width sits in the bottom fraction of its recent range, the
    market is coiling. A close above the prior N-bar high on the back of that
    compression is the break. Exit on the prior M-bar low or the time stop.
    Compression is measured on the bar BEFORE the breakout so the breakout bar
    cannot qualify itself.
    """
    d = _base(df, int(p.get("atr_n", 14)))
    look, exit_look = int(p.get("look", 20)), int(p.get("exit_look", 10))
    comp_look, pct = int(p.get("compression_look", 100)), float(p.get("pct", 30))
    time_stop = int(p.get("time_stop", 48))
    d["stop_atr"] = float(p.get("stop_atr", 2.0))

    hi, _ = donchian(d, look)
    _, lo = donchian(d, exit_look)
    mid = sma(d["close"], 20)
    width = (d["close"].rolling(20, min_periods=20).std(ddof=0) / mid).replace([np.inf, -np.inf], np.nan)
    # Rank shifted by one bar: compression is measured BEFORE the breakout bar,
    # so the breakout itself cannot qualify its own setup.
    compressed = pct_rank(width, comp_look).shift(1) <= pct

    close, hh, ll = d["close"].to_numpy(), hi.to_numpy(), lo.to_numpy()
    cc = compressed.to_numpy(dtype=bool)   # NaN comparisons are already False

    want = np.zeros(len(d), dtype=int)
    in_pos, held = 0, 0
    for i in range(len(d)):
        if in_pos:
            held += 1
            if (np.isfinite(ll[i]) and close[i] < ll[i]) or held >= time_stop:
                in_pos, held = 0, 0
        elif np.isfinite(hh[i]) and close[i] > hh[i] and cc[i]:
            in_pos, held = 1, 0
        want[i] = in_pos
    d["want_long"] = want
    return d


STRATEGIES.update({
    "pullback_ema": pullback_ema,
    "rsi2_trend": rsi2_trend,
    "squeeze_breakout": squeeze_breakout,
})

GRIDS = {
    "trend_ema": [
        {"fast": 20, "slow": 50, "trend_n": 200},
        {"fast": 30, "slow": 80, "trend_n": 200},
        {"fast": 12, "slow": 26, "trend_n": 200},
    ],
    "range_mr": [
        {"z_entry": 1.8, "adx_max": 20.0, "lookback": 48},
        {"z_entry": 2.0, "adx_max": 20.0, "lookback": 48},
        {"z_entry": 2.2, "adx_max": 20.0, "lookback": 48},
        {"z_entry": 2.0, "adx_max": 25.0, "lookback": 48},
        {"z_entry": 2.0, "adx_max": 20.0, "lookback": 72},
    ],
    "donchian_vol": [
        {"entry_n": 30, "exit_n": 10},
        {"entry_n": 30, "exit_n": 20},
        {"entry_n": 55, "exit_n": 20},
        {"entry_n": 55, "exit_n": 10},
        {"entry_n": 80, "exit_n": 20},
    ],
    # Income strategies: 3 configs each. Small grids on purpose -- a big grid
    # would just find the best-looking noise.
    "pullback_ema": [
        {"fast": 21, "slow": 55, "trend_n": 200, "touch": 3, "time_stop": 24},
        {"fast": 21, "slow": 55, "trend_n": 200, "touch": 3, "time_stop": 12},
        {"fast": 34, "slow": 89, "trend_n": 200, "touch": 4, "time_stop": 24},
    ],
    "rsi2_trend": [
        {"rsi_entry": 5, "exit_rsi": 60, "trend_n": 200, "time_stop": 6},
        {"rsi_entry": 10, "exit_rsi": 60, "trend_n": 200, "time_stop": 6},
        {"rsi_entry": 15, "exit_rsi": 65, "trend_n": 200, "time_stop": 12},
    ],
    "squeeze_breakout": [
        {"look": 20, "exit_look": 10, "pct": 30, "time_stop": 48},
        {"look": 20, "exit_look": 10, "pct": 50, "time_stop": 48},
        {"look": 12, "exit_look": 6, "pct": 35, "time_stop": 24},
    ],
}

# Which strategies each timeframe is tested on. The daily study (already
# reported) keeps its original three so it stays reproducible.
# Registered so the research can be reproduced from this file, but they lost money
# out of sample on both 1h and 4h bars. See research/results/report_income.md.
RESEARCH_ONLY = {"pullback_ema", "rsi2_trend", "squeeze_breakout"}

STRATEGY_SETS = {
    "1Day": ["trend_ema", "range_mr", "donchian_vol"],
    "4Hour": ["trend_ema", "range_mr", "donchian_vol",
              "pullback_ema", "rsi2_trend", "squeeze_breakout"],
    "1Hour": ["trend_ema", "range_mr", "donchian_vol",
              "pullback_ema", "rsi2_trend", "squeeze_breakout"],
}


def apply_strategy(name: str, df: pd.DataFrame, params: dict) -> pd.DataFrame:
    """Run a registered strategy, or one of the disabled engine rules.

    The rule modules are not in STRATEGIES on purpose: they are reachable only
    through engine.strategies, so a config typo cannot silently arm one.
    """
    if name in STRATEGIES:
        return STRATEGIES[name](df, params or {})
    from rules_orb_crt import RULES

    if name in RULES:
        return RULES[name](df, params or {})
    raise ValueError(f"unknown strategy {name!r}")


# --------------------------------------------------------------------------- #
# DATA
# --------------------------------------------------------------------------- #

ALPACA_TF_SECONDS = {"1Min": 60, "5Min": 300, "15Min": 900, "1Hour": 3600, "4Hour": 14400, "1Day": 86400}
SOURCE_TF = {"4Hour": "1Hour", "1Day": "1Day", "1Hour": "1Hour"}
RESAMPLE = {"4Hour": "4h", "1Day": "1D", "1Hour": "1h"}
BARS_PER_BUCKET = {"4Hour": 4, "1Day": 24, "1Hour": 1}
BARS = ["open", "high", "low", "close", "volume"]


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _coinbase_chunk(product: str, granularity: int, start: datetime, end: datetime) -> pd.DataFrame:
    params = {"granularity": granularity, "start": _iso(start), "end": _iso(end)}
    r = request_with_retries("GET", f"{COINBASE}/products/{product}/candles",
                             params=params, timeout=30,
                             headers={"User-Agent": "paper-crypto-bot/1.0"})
    r.raise_for_status()
    rows = r.json()
    if not rows:
        return pd.DataFrame(columns=BARS)
    df = pd.DataFrame(rows, columns=["time", "low", "high", "open", "close", "volume"])
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    return df.set_index("time").sort_index()[BARS]


def fetch_coinbase_history(symbol: str, start: datetime, end: datetime,
                           granularity: int = 3600, pause: float = 0.05) -> pd.DataFrame:
    """Paginated OHLCV from Coinbase (free, no key). Used by the backtest."""
    product = symbol.replace("/", "-").upper()
    frames: list[pd.DataFrame] = []
    cursor, guard = end, 0
    while cursor > start and guard < 2000:
        guard += 1
        chunk_start = max(start, cursor - timedelta(seconds=granularity * 299))
        chunk = _coinbase_chunk(product, granularity, chunk_start, cursor)
        if chunk.empty:
            cursor = chunk_start - timedelta(seconds=granularity)
            if cursor <= start:
                break
            time.sleep(pause)
            continue
        frames.append(chunk)
        oldest = chunk.index.min().to_pydatetime()
        # `oldest >= cursor` means the API gave us no new history (it can return a
        # single boundary candle); without this the loop spins to its guard.
        if oldest <= start or oldest >= cursor:
            break
        cursor = oldest
        time.sleep(pause)
    if not frames:
        raise RuntimeError(f"No Coinbase candles for {product}")
    df = pd.concat(frames)
    return df[~df.index.duplicated(keep="last")].sort_index()


class DataError(RuntimeError):
    """A market-data request failed. Carries the HTTP status so summary.txt can
    show a fault instead of a shrug."""

    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


def fetch_alpaca_crypto_bars(api_key: str, api_secret: str, symbol: str,
                             timeframe: str = "1Day",
                             start: datetime | None = None,
                             end: datetime | None = None,
                             limit: int = 1000, pages: int = 5,
                             data_url: str = DATA_URL,
                             log: Logger | None = None) -> pd.DataFrame:
    """OHLCV from Alpaca's crypto bars endpoint.

    `start` MUST be sent. Alpaca documents its default as "the beginning of the
    current day", so a 1Day request without `start` asks for today only -- whose
    single bar is still forming and gets dropped, leaving zero bars. That was
    the live-run bug: valid keys, HTTP 200, nothing to compute on.

    `limit` caps the page, and per Alpaca's docs it counts data points across
    all requested symbols, not per symbol, so the caller requests one symbol and
    follows `next_page_token` until it runs out.
    """
    headers = {"APCA-API-KEY-ID": api_key, "APCA-API-SECRET-KEY": api_secret,
               "accept": "application/json"}
    start = start or (_now() - timedelta(days=400))
    end = end or _now()
    rows: list[dict] = []
    token, status, page = None, None, 0
    while page < max(1, pages):
        page += 1
        params = {"symbols": symbol, "timeframe": timeframe,
                  "start": _iso(start), "end": _iso(end),
                  "limit": limit, "sort": "asc"}
        if token:
            params["page_token"] = token
        try:
            r = request_with_retries("GET", f"{data_url}/v1beta3/crypto/us/bars",
                                     params=params, headers=headers, timeout=30)
        except (HttpError, requests.RequestException) as exc:
            raise DataError(f"Alpaca bars request failed for {symbol}: {exc}") from exc
        status = r.status_code
        if r.status_code >= 400:
            detail = (f"HTTP {r.status_code} {r.request.url} "
                      f"body={' '.join(r.text.split())[:200]!r}")
            if log:
                log(f"ALPACA BARS {symbol} {timeframe}: {detail}")
            raise DataError(f"Alpaca bars {detail}", r.status_code)
        try:
            payload = r.json()
        except ValueError:
            if log:
                log(f"ALPACA BARS {symbol} {timeframe}: HTTP {r.status_code} "
                    f"non-JSON body={r.text[:200]!r}")
            raise DataError(f"Alpaca bars HTTP {r.status_code} returned non-JSON "
                            f"body={r.text[:120]!r}", r.status_code)
        chunk = (payload.get("bars") or {}).get(symbol) or []
        rows.extend(chunk)
        token = payload.get("next_page_token")
        if log:
            log(f"ALPACA BARS {symbol} {timeframe}: page {page} HTTP {r.status_code} "
                f"got {len(chunk)} (total {len(rows)}) start={params['start']} "
                f"end={params['end']} limit={limit} next_page={'yes' if token else 'no'}")
        if not token or not chunk:
            break
    if not rows:
        raise DataError(f"Alpaca returned 0 bars for {symbol} {timeframe} "
                        f"start={_iso(start)} end={_iso(end)} (HTTP {status})", status)
    df = pd.DataFrame(rows)
    df["t"] = pd.to_datetime(df["t"], utc=True)
    df = df.rename(columns={"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})
    return df.drop_duplicates(subset="t", keep="last").set_index("t").sort_index()[BARS]


def fetch_trend_bars(cfg: dict, log: Logger, symbol: str, timeframe: str,
                     lookback: int) -> tuple[pd.DataFrame, str]:
    """Closed bars for the trend lane: Alpaca first, Coinbase as a loud fallback.

    The trend lane must never be silently blind. Every failure to reach 260
    usable bars is logged with the request and the HTTP status, the fallback
    announces itself, and the summary carries the fault.
    """
    src = SOURCE_TF[timeframe]
    need = max(int(lookback), 260)
    src_bars = need * BARS_PER_BUCKET[timeframe] if src != timeframe else need
    span = timedelta(seconds=ALPACA_TF_SECONDS[src] * (src_bars + BARS_PER_BUCKET[timeframe] * 2))
    start, end = _now() - span, _now()

    problem = None
    try:
        raw = fetch_alpaca_crypto_bars(cfg["api_key"], cfg["api_secret"], symbol,
                                       timeframe=src, start=start, end=end,
                                       limit=min(10000, src_bars + 200), pages=5, log=log)
        raw = drop_forming_bar(raw, src)
        bars = resample_ohlcv(raw, timeframe) if src != timeframe else raw
        if len(bars) >= 260:
            return bars, "alpaca"
        problem = f"Alpaca gave only {len(bars)} closed {timeframe} bars (need 260)"
    except DataError as exc:
        problem = str(exc)
    except Exception as exc:
        problem = f"Alpaca bars {type(exc).__name__}: {exc}"

    log(f"DATA FALLBACK {symbol}: {problem} -- trying Coinbase candles instead")
    gran = 86400 if timeframe == "1Day" else 3600
    cb_span = timedelta(seconds=gran * (src_bars + 120))
    try:
        raw = fetch_coinbase_history(symbol, _now() - cb_span, _now(),
                                     granularity=gran, pause=0.05)
        raw = raw.iloc[:-1]                      # drop the still-forming candle
        # Only 4Hour is built FROM hourly candles; 1Day and 1Hour are used as-is.
        bars = resample_ohlcv(raw, timeframe) if timeframe == "4Hour" else raw
    except Exception as exc:
        raise DataError(f"{problem}; Coinbase fallback also failed: {exc}") from exc
    if len(bars) < 260:
        raise DataError(f"{problem}; Coinbase fallback gave only {len(bars)} {timeframe} bars")
    log(f"DATA FALLBACK OK {symbol}: {len(bars)} closed {timeframe} bars from Coinbase, "
        f"Alpaca gave nothing usable ({problem})")
    return bars, "coinbase"


def fetch_alpaca_latest_price(api_key: str, api_secret: str, symbol: str,
                              data_url: str = DATA_URL) -> float | None:
    """Last traded price. Stops must be checked against this, not yesterday's close."""
    headers = {"APCA-API-KEY-ID": api_key, "APCA-API-SECRET-KEY": api_secret,
               "accept": "application/json"}
    try:
        r = request_with_retries("GET", f"{data_url}/v1beta3/crypto/us/latest/trades",
                                 params={"symbols": symbol}, headers=headers, timeout=20)
        r.raise_for_status()
        trade = ((r.json().get("trades") or {}).get(symbol) or {})
        price = trade.get("p")
        return float(price) if price is not None else None
    except Exception:
        return None


def drop_forming_bar(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Drop the last bar if its period has not closed yet (anti-lookahead)."""
    if df.empty:
        return df
    if df.index[-1].to_pydatetime() + timedelta(seconds=ALPACA_TF_SECONDS[timeframe]) > datetime.now(timezone.utc):
        return df.iloc[:-1]
    return df


def resample_ohlcv(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Build higher-timeframe bars from 1h bars. Only complete buckets survive."""
    if df.empty:
        return df
    rule, expected = RESAMPLE[timeframe], BARS_PER_BUCKET[timeframe]
    g = df.resample(rule, label="left", closed="left")
    out = g.agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    out = out[(g["close"].count() == expected) & out["close"].notna()]
    if len(out) and out.index[-1].to_pydatetime() + timedelta(seconds=ALPACA_TF_SECONDS[timeframe]) > datetime.now(timezone.utc):
        out = out.iloc[:-1]
    return out


# --------------------------------------------------------------------------- #
# ALPACA CLIENT
# --------------------------------------------------------------------------- #


def norm(symbol: str) -> str:
    """'BTC/USD' -> 'BTCUSD' (how Alpaca reports positions)."""
    return symbol.replace("/", "").upper()


class AlpacaError(RuntimeError):
    pass


class AlpacaClient:
    def __init__(self, key: str, secret: str, base_url: str, timeout: int = 30):
        self.base_url, self.timeout = base_url.rstrip("/"), timeout
        # Second lock on real money: even if a config mistakenly points at the
        # live host, nothing is sent without an explicit ALLOW_LIVE=true.
        if (self.base_url == BASE_URLS["live"]
                and os.environ.get("ALLOW_LIVE", "").strip().lower() not in TRUTHY):
            raise AlpacaError(
                "Refusing to talk to the LIVE Alpaca endpoint: set BOT_MODE=live AND "
                "ALLOW_LIVE=true only when you deliberately mean real money. "
                "Nothing was traded."
            )
        self.session = requests.Session()
        self.session.headers.update({
            "APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret,
            "accept": "application/json", "content-type": "application/json",
        })

    def _request(self, method: str, path: str, **kwargs):
        url = f"{self.base_url}{path}"
        try:
            r = request_with_retries(method, url, timeout=self.timeout, attempts=3,
                                     session=self.session, **kwargs)
        except HttpError as exc:
            raise AlpacaError(f"{method} {path} failed after retries: {exc}") from exc
        if r.status_code >= 400:
            raise AlpacaError(f"{method} {path} -> {r.status_code}: {r.text[:400]}")
        try:
            return r.json() if r.text else {}
        except ValueError as exc:
            raise AlpacaError(f"{method} {path} -> HTTP {r.status_code} non-JSON body: "
                              f"{r.text[:200]!r}") from exc

    def account(self) -> dict:
        return self._request("GET", "/v2/account")

    def positions(self) -> list[dict]:
        pos = self._request("GET", "/v2/positions") or []
        return pos if isinstance(pos, list) else []

    def submit_order(self, symbol: str, qty: float, side: str,
                     order_type: str = "market", time_in_force: str = "gtc") -> dict:
        body = {"symbol": symbol, "qty": f"{qty:.9f}".rstrip("0").rstrip("."), "side": side,
                "type": order_type, "time_in_force": time_in_force}
        return self._request("POST", "/v2/orders", json=body)

    def get_order(self, order_id: str) -> dict:
        return self._request("GET", f"/v2/orders/{order_id}")

    def close_position(self, symbol: str) -> dict:
        return self._request("DELETE", f"/v2/positions/{quote(symbol, safe='')}")


# --------------------------------------------------------------------------- #
# BACKTEST
# --------------------------------------------------------------------------- #

BARS_PER_YEAR = {"4Hour": 6 * 365, "1Hour": 24 * 365, "1Day": 365}


@dataclass
class Costs:
    fee_bps: float = 20.0        # per side, deliberately above Alpaca's taker fee
    slip_bps: float = 5.0        # per side
    initial_equity: float = 100_000.0
    risk_pct: float = 1.0
    max_position_pct: float = 25.0
    max_positions: int = 2
    min_notional: float = 25.0
    bars_per_year: int = 365


@dataclass
class BacktestResult:
    strategy: str
    params: dict
    start: str
    end: str
    cagr: float = 0.0
    total_return: float = 0.0
    sharpe: float = 0.0
    max_drawdown: float = 0.0
    win_rate: float = 0.0
    trades: int = 0
    avg_trade_hours: float = 0.0
    avg_trade_pct: float = 0.0
    exposure: float = 0.0
    final_equity: float = 0.0
    buy_hold_cagr: dict = field(default_factory=dict)
    equity_curve: pd.Series | None = None
    trade_log: list = field(default_factory=list)

    def summary(self) -> dict:
        d = asdict(self)
        d.pop("equity_curve", None)
        d.pop("trade_log", None)
        return d


def _cost(notional: float, c: Costs) -> float:
    """Commission only. Slippage is NOT charged here -- it is applied to the
    fill price (open*(1+slip) on entry, px*(1-slip) on exit), so charging it
    again would double-count it. Per-side total = fee_bps + slip_bps."""
    return notional * c.fee_bps / 10_000.0


def run_backtest(data: dict[str, pd.DataFrame], strategy: str, params: dict,
                 costs: Costs | None = None, start=None, end=None) -> BacktestResult:
    """Portfolio backtest. Signal at close of bar i -> fill at open of bar i+1.

    Long only, cash only. Stops are checked intrabar against the low, and a gap
    through the stop fills at the open.
    """
    c = costs or Costs()
    frames = {}
    for sym, df in data.items():
        d = df
        if start is not None:
            d = d[d.index >= pd.Timestamp(start, tz="UTC")]
        if end is not None:
            d = d[d.index <= pd.Timestamp(end, tz="UTC")]
        if len(d) < 220:
            raise RuntimeError(f"Not enough bars for {sym} in window ({len(d)})")
        frames[sym] = apply_strategy(strategy, d, params)

    arr, pos_of = {}, {}
    for sym, d in frames.items():
        arr[sym] = {
            "open": d["open"].to_numpy(float), "low": d["low"].to_numpy(float),
            "close": d["close"].to_numpy(float), "want": d["want_long"].to_numpy(int),
            "atr": d["atr"].to_numpy(float), "stop_atr": d["stop_atr"].to_numpy(float),
        }
        pos_of[sym] = {ts: i for i, ts in enumerate(d.index)}

    timeline = sorted(set().union(*[set(f.index) for f in frames.values()]))
    cash = c.initial_equity
    positions: dict[str, dict] = {}
    last_close: dict[str, float] = {}
    equity_points, trades = [], []
    bars_in_market = 0

    for t in timeline:
        for sym, a in arr.items():
            i = pos_of[sym].get(t)
            if i is None:
                continue
            o, lo = a["open"][i], a["low"][i]

            if sym in positions:
                pos, exit_px, reason = positions[sym], None, None
                if o <= pos["stop"]:
                    exit_px, reason = o, "stop_gap"
                elif i > 0 and a["want"][i - 1] == 0:
                    exit_px, reason = o, "signal"
                elif lo <= pos["stop"]:
                    exit_px, reason = pos["stop"], "stop"
                if exit_px is not None:
                    px = exit_px * (1 - c.slip_bps / 10_000.0)
                    notional = pos["qty"] * px
                    fee = _cost(notional, c)
                    cash += notional - fee
                    pnl = (notional - fee) - pos["cost"]
                    trades.append({
                        "symbol": sym, "entry_time": pos["entry_time"], "exit_time": t,
                        "entry_price": round(pos["entry_price"], 4), "exit_price": round(px, 4),
                        "qty": round(pos["qty"], 8), "pnl": round(pnl, 2),
                        "pnl_pct": round(100.0 * pnl / pos["cost"], 3), "reason": reason,
                        "hours": round((t - pos["entry_time"]).total_seconds() / 3600.0, 1),
                    })
                    del positions[sym]

            if i == 0 or sym in positions or a["want"][i - 1] != 1:
                continue
            if len(positions) >= c.max_positions:
                continue
            atr_val, entry_open = float(a["atr"][i - 1]), o
            if not np.isfinite(atr_val) or atr_val <= 0 or entry_open <= 0:
                continue
            equity_now = cash + sum(p["qty"] * last_close.get(s, p["entry_price"])
                                    for s, p in positions.items())
            stop_dist = float(a["stop_atr"][i - 1]) * atr_val
            if stop_dist <= 0:
                continue
            qty = (equity_now * c.risk_pct / 100.0) / stop_dist
            px = entry_open * (1 + c.slip_bps / 10_000.0)
            notional = qty * px
            cap = equity_now * c.max_position_pct / 100.0
            if notional > cap:
                qty, notional = cap / px, cap
            if notional > cash * 0.999:
                qty, notional = (cash * 0.999) / px, cash * 0.999
            if notional < c.min_notional:
                continue
            fee = _cost(notional, c)
            cash -= notional + fee
            positions[sym] = {"qty": qty, "entry_price": px, "entry_time": t,
                              "stop": px - stop_dist, "cost": notional + fee}

        for sym, a in arr.items():
            i = pos_of[sym].get(t)
            if i is not None:
                last_close[sym] = float(a["close"][i])
        equity = cash + sum(p["qty"] * last_close.get(s, p["entry_price"]) for s, p in positions.items())
        if positions:
            bars_in_market += 1
        equity_points.append((t, equity))

    for sym, pos in list(positions.items()):
        px = last_close.get(sym, pos["entry_price"])
        notional = pos["qty"] * px
        fee = _cost(notional, c)
        trades.append({"symbol": sym, "entry_time": pos["entry_time"], "exit_time": timeline[-1],
                       "entry_price": round(pos["entry_price"], 4), "exit_price": round(px, 4),
                       "qty": round(pos["qty"], 8), "pnl": round(notional - fee - pos["cost"], 2),
                       "pnl_pct": round(100.0 * (notional - fee - pos["cost"]) / pos["cost"], 3),
                       "reason": "open_at_end",
                       "hours": round((timeline[-1] - pos["entry_time"]).total_seconds() / 3600.0, 1)})

    eq = pd.Series({t: v for t, v in equity_points}).sort_index()
    res = BacktestResult(strategy=strategy, params=dict(params), start=str(eq.index.min().date()),
                         end=str(eq.index.max().date()), equity_curve=eq, trade_log=trades)
    years = max((eq.index[-1] - eq.index[0]).days / 365.25, 1e-9)
    res.final_equity = round(float(eq.iloc[-1]), 2)
    res.total_return = round(float(eq.iloc[-1] / c.initial_equity - 1.0), 4)
    res.cagr = round(float((eq.iloc[-1] / c.initial_equity) ** (1.0 / years) - 1.0), 4)
    rets = eq.pct_change().dropna()
    if rets.std(ddof=0) > 0:
        res.sharpe = round(float(rets.mean() / rets.std(ddof=0) * np.sqrt(c.bars_per_year)), 2)
    res.max_drawdown = round(float((eq / eq.cummax() - 1.0).min()), 4)
    if trades:
        pnls = [t["pnl"] for t in trades]
        res.trades = len(trades)
        res.win_rate = round(float(np.mean([p > 0 for p in pnls])), 3)
        res.avg_trade_hours = round(float(np.mean([t["hours"] for t in trades])), 1)
        res.avg_trade_pct = round(float(np.mean([t["pnl_pct"] for t in trades])), 3)
    res.exposure = round(bars_in_market / max(len(timeline), 1), 3)
    bh = {}
    for sym, d in frames.items():
        d2 = d[(d.index >= eq.index[0]) & (d.index <= eq.index[-1])]
        if len(d2) > 1:
            yrs = max((d2.index[-1] - d2.index[0]).days / 365.25, 1e-9)
            bh[sym] = round(float((d2["close"].iloc[-1] / d2["close"].iloc[0]) ** (1 / yrs) - 1), 4)
    res.buy_hold_cagr = bh
    return res


def yearly_returns(eq: pd.Series) -> dict[str, float]:
    out = {}
    for year, chunk in eq.groupby(eq.index.year):
        if len(chunk) >= 2:
            out[str(year)] = round(float(chunk.iloc[-1] / chunk.iloc[0] - 1.0), 4)
    return out


def performance_extras(eq: pd.Series, trade_log: list, initial: float) -> dict:
    """Monthly income stats and losing streaks -- what 'steady income' actually means.

    The income figures are the average monthly percentage return applied to a
    fixed notional, so they answer 'if this ran on $1,000 / R10,000, what would a
    typical month pay after costs?'. They are averages, not promises: the spread
    of monthly returns is reported alongside so nobody mistakes the mean for the
    experience.
    """
    years = max((eq.index[-1] - eq.index[0]).days / 365.25, 1e-9)
    m = eq.resample("ME").last()
    if len(m):
        m.iloc[0] = initial          # so the first month is measured from day one
    mr = m.pct_change().dropna()

    worst_streak, cur = 0, 0
    for t in trade_log:
        if float(t.get("pnl", 0.0)) <= 0.0:
            cur += 1
            worst_streak = max(worst_streak, cur)
        else:
            cur = 0

    avg_month_pct = float(mr.mean()) if len(mr) else 0.0
    out = {
        "years": round(float(years), 2),
        "trades_per_year": round(len(trade_log) / years, 1),
        "n_months": int(len(mr)),
        "months_profitable_pct": round(float((mr > 0).mean()) * 100, 1) if len(mr) else 0.0,
        "avg_month_pct": round(avg_month_pct * 100, 3),
        "median_month_pct": round(float(mr.median()) * 100, 3) if len(mr) else 0.0,
        "worst_month_pct": round(float(mr.min()) * 100, 2) if len(mr) else 0.0,
        "best_month_pct": round(float(mr.max()) * 100, 2) if len(mr) else 0.0,
        "worst_losing_streak": int(worst_streak),
    }
    # Income view on a fixed notional, after costs, compounding monthly.
    monthly = avg_month_pct
    out["income_usd_1000_per_month"] = round(1000.0 * monthly, 2)
    out["income_zar_10000_per_month"] = round(10000.0 * monthly, 2)
    out["income_usd_1000_per_year"] = round(1000.0 * ((1.0 + monthly) ** 12 - 1.0), 2)
    out["income_zar_10000_per_year"] = round(10000.0 * ((1.0 + monthly) ** 12 - 1.0), 2)
    return out


# --------------------------------------------------------------------------- #
# STATE + LOCK
# --------------------------------------------------------------------------- #

STATE_VERSION = 1
LOCK_TTL_MINUTES = 25


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _empty_state() -> dict:
    return {"version": STATE_VERSION, "updated_at": None, "last_run_id": None, "day": None,
            "day_start_equity": None, "kill_switch_tripped": False, "halted_reason": None,
            "positions": {}, "last_bar": {}, "pending": {}, "closed_trades": [], "errors": []}


def _atomic_write_text(path: Path, text: str) -> None:
    """Write to a temp file, fsync, then replace. A kill mid-write leaves the
    old file intact rather than a half-written one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def load_state(path: str | Path) -> dict:
    """Load the book. A corrupt file is a STOP, never an empty starting point."""
    p = Path(path)
    if not p.exists():
        return _empty_state()
    try:
        data = json.loads(p.read_text())
    except (ValueError, OSError) as exc:
        raise StateError(
            f"state file {p} is unreadable or corrupt ({type(exc).__name__}: {exc}). "
            "Refusing to trade from an unknown book. Restore the backup with "
            "'python bot.py --restore-state' (see docs/RUNBOOK.md)."
        ) from exc
    if not isinstance(data, dict):
        raise StateError(f"state file {p} is not a JSON object -- refusing to trade")
    version = data.get("version", STATE_VERSION)
    if not isinstance(version, int) or version > STATE_VERSION:
        raise StateError(
            f"state file {p} has schema version {version!r}; this bot understands "
            f"{STATE_VERSION}. Refusing to trade."
        )
    base = _empty_state()
    base.update(data)
    return base


def save_state(path: str | Path, state: dict, keep_backup: bool = True) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = _now().isoformat(timespec="seconds")
    payload = json.dumps(state, indent=2, sort_keys=True, default=str)
    # Keep the PREVIOUS good file as the backup, then swap the new one in.
    if keep_backup and p.exists():
        try:
            _atomic_write_text(p.with_name(p.stem + ".backup.json"), p.read_text())
        except OSError:
            pass
    _atomic_write_text(p, payload)


class Lock:
    """Stops two overlapping runs from both trading. Stale after LOCK_TTL."""

    def __init__(self, path: str | Path = "state/lock.json", run_id: str | None = None):
        self.path = Path(path)
        self.run_id = run_id or _now().strftime("%Y%m%dT%H%M%SZ")
        self.acquired = False

    def acquire(self) -> tuple[bool, str]:
        if self.path.exists():
            try:
                started = datetime.fromisoformat(json.loads(self.path.read_text())["started_at"])
                age = (_now() - started).total_seconds() / 60.0
                if age < LOCK_TTL_MINUTES:
                    return False, f"another run holds the lock (started {age:.1f} min ago)"
            except Exception:
                pass
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"run_id": self.run_id, "pid": os.getpid(),
                                         "started_at": _now().isoformat()}))
        self.acquired = True
        return True, "locked"

    def release(self) -> None:
        if self.acquired:
            try:
                self.path.unlink()
            except OSError:
                pass
        self.acquired = False


# --------------------------------------------------------------------------- #
# THE RUNNER
# --------------------------------------------------------------------------- #

STATE_PATH = Path("state/state.json")
LOG_PATH = Path("logs/bot.log")
MAX_LOG_LINES = 4000


def restore_state(path: str | Path = STATE_PATH, backup: str | Path | None = None) -> str:
    """Put the last known-good book back. Refuses a backup that is not valid JSON."""
    p = Path(path)
    b = Path(backup) if backup else p.with_name(p.stem + ".backup.json")
    if not b.exists():
        raise StateError(f"no state backup at {b} -- nothing to restore from")
    try:
        data = json.loads(b.read_text())
    except (ValueError, OSError) as exc:
        raise StateError(f"state backup {b} is unreadable ({exc}) -- refusing to restore it") from exc
    if not isinstance(data, dict):
        raise StateError(f"state backup {b} is not a JSON object -- refusing to restore it")
    _atomic_write_text(p, json.dumps(data, indent=2, sort_keys=True, default=str))
    return (f"STATE RESTORED: {p} now holds the book from {b} "
            f"(saved {data.get('updated_at') or 'unknown time'}, "
            f"{len(data.get('positions') or {})} positions).")


def exposure_numbers(equity: float, positions: dict, prices: dict) -> tuple[float, float]:
    """(exposure %, worst-case loss %) for the RISK line.

    Worst case = every position gaps straight to its stop at once. A position
    with no stop is treated as a full loss of its notional.
    """
    if equity <= 0:
        return 0.0, 0.0
    exposure = worst = 0.0
    for sym, book in (positions or {}).items():
        qty = float(book.get("qty") or 0.0)
        px = float(prices.get(sym) or book.get("entry_price") or 0.0)
        notional = abs(qty * px)
        exposure += notional
        stop = float(book.get("stop") or 0.0)
        worst += abs(qty) * max(px - stop, 0.0) if stop else notional
    return 100.0 * exposure / equity, 100.0 * worst / equity


class Logger:
    def __init__(self, run_id: str):
        self.run_id, self.lines = run_id, []
        self.secrets: list[str] = []
        # Subsystems that failed this run; the summary line prints them and the
        # process exits non-zero so GitHub shows red.
        self.failures: list[str] = []
        # Filled by cycle() so write_summary can tell a fault from a quiet market.
        self.trend_status = {"errors": [], "bars": {}, "fallback": False, "positions": 0}
        # Filled by cycle()/rotation_cycle()/main() for the daily journal.
        self.run_facts: dict = {}

    def register_secrets(self, values) -> None:
        """Remember the live credentials so no log line can ever contain them."""
        self.secrets = [str(v) for v in values if v and len(str(v)) >= 6]

    def scrub(self, msg: str) -> str:
        for s in self.secrets:
            if s in msg:
                msg = msg.replace(s, "***REDACTED***")
        return msg

    def __call__(self, msg: str) -> None:
        line = f"{_now():%Y-%m-%dT%H:%M:%SZ} [{self.run_id}] {self.scrub(str(msg))}"
        print(line, flush=True)
        self.lines.append(line)

    def flush(self) -> None:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        old = LOG_PATH.read_text().splitlines() if LOG_PATH.exists() else []
        LOG_PATH.write_text("\n".join((old + self.lines)[-MAX_LOG_LINES:]) + "\n")


def wait_for_fill(client: AlpacaClient, order: dict, log: Logger, timeout: float = 25.0) -> dict:
    oid, last = order.get("id"), order
    if not oid:
        return order
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            last = client.get_order(oid)
        except AlpacaError as exc:
            log(f"  order poll error (reconciled next run): {exc}")
            return last
        if (last.get("status") or "").lower() in ("filled", "canceled", "cancelled", "rejected", "expired"):
            return last
        time.sleep(2.0)
    return last


def size_position(equity: float, price: float, atr_val: float, stop_atr: float, cfg: dict):
    """Risk-based size: qty = (equity * risk%) / (stop_atr * ATR). Returns (notional, stop)."""
    stop_dist = stop_atr * atr_val
    if stop_dist <= 0 or price <= 0:
        return 0.0, 0.0
    notional = (equity * cfg["risk_per_trade_pct"] / 100.0 / stop_dist) * price
    return min(notional, equity * cfg["max_position_pct"] / 100.0), price - stop_dist


def cycle(cfg: dict, log: Logger, dry_run: bool = False) -> int:
    client = None if dry_run else AlpacaClient(cfg["api_key"], cfg["api_secret"], cfg["base_url"])
    state_file = Path("state/dryrun_state.json") if dry_run else STATE_PATH
    state = load_state(state_file)
    tf, p = cfg["timeframe"], cfg["params"]
    rc, seen_prices = 0, {}
    entered, exited, capped = [], [], 0

    # ---- account, kill switch ------------------------------------------------
    if dry_run:
        equity, actual = 100_000.0, {}
        log("DRY RUN: no Alpaca calls, $100,000 notional equity, no orders")
    else:
        try:
            equity = float(client.account()["equity"])
            actual = {norm(x["symbol"]): x for x in client.positions()}
        except AlpacaError as exc:
            log(f"ACCOUNT ERROR: {exc} -- no orders placed this cycle")
            log.failures.append("alpaca:account")
            return 1
        log(f"mode={cfg['mode']} equity=${equity:,.2f} open_positions={len(actual)}")

    today = _now().date().isoformat()
    if state.get("day") != today:
        state.update(day=today, day_start_equity=equity,
                     kill_switch_tripped=False, halted_reason=None)
        log(f"new UTC day {today}: day_start_equity=${equity:,.2f}")

    limit = float(cfg["daily_loss_limit_pct"])
    day_start = float(state.get("day_start_equity") or equity)
    if equity <= day_start * (1.0 - limit / 100.0) and not state.get("kill_switch_tripped"):
        state["kill_switch_tripped"] = True
        state["halted_reason"] = (f"daily loss limit: equity ${equity:,.2f} is {limit}% "
                                  f"under day start ${day_start:,.2f}")
    # ---- drawdown guard (fail closed) ---------------------------------------
    try:
        peak_equity = guard.read_peak(state, equity)
    except guard.GuardError as exc:
        raise StateError(f"drawdown guard cannot read peak equity ({exc}) -- refusing to trade")
    drawdown = guard.drawdown_pct(peak_equity, equity)
    if drawdown > guard.KILL_DRAWDOWN_PCT:
        was_tripped = bool(state.get("kill_switch_tripped"))
        state["kill_switch_tripped"] = True
        if not was_tripped:
            state["halted_reason"] = (
                f"drawdown kill switch: equity ${equity:,.2f} is {drawdown:.2f}% under peak "
                f"${peak_equity:,.2f} (limit {guard.KILL_DRAWDOWN_PCT:.0f}%)")
        log(f"DRAWDOWN HALT -- {drawdown:.2f}% under peak ${peak_equity:,.2f}; no new entries")
    if state.get("kill_switch_tripped"):
        log(f"KILL SWITCH ACTIVE -- no new entries today ({state.get('halted_reason')})")

    # ---- the execution engine: every entry passes through it ----------------
    eng = execution.Engine(cfg, state, equity=equity, log=log, day=today)
    rule_name = execution.active_strategy(cfg)
    rule_edge = execution.rule_edge_bps(cfg, rule_name)
    if rule_name:
        log(f"ENGINE rule={rule_name} enabled -- every entry still passes the risk gate")

    # ---- reconcile reality with belief --------------------------------------
    for sym in (cfg["symbols"] if not dry_run else []):
        held, book = actual.get(norm(sym)), state["positions"].get(sym)
        if held and not book:
            qty = float(held["qty"])
            entry = float(held.get("avg_entry_price") or held.get("current_price") or 0)
            log(f"RECONCILE {sym}: Alpaca holds {qty} that state did not know about -- adopting")
            state["positions"][sym] = {
                "qty": qty, "entry_price": entry, "stop": 0.0, "adopted": True,
                "entry_at": _now().isoformat(timespec="seconds"),
                "stop_atr": float(p.get("stop_atr", 2.5)),
            }
        elif book and not held:
            # A fill can take a moment to show up in /v2/positions. Dropping the
            # record too early would let the bot open a second position, so a
            # very recent entry is given the benefit of the doubt.
            opened = book.get("entry_at")
            fresh = False
            if opened:
                try:
                    fresh = (_now() - datetime.fromisoformat(opened)).total_seconds() < 1800
                except ValueError:
                    fresh = False
            if fresh:
                log(f"RECONCILE {sym}: not visible at Alpaca yet but opened <30 min ago -- keeping it")
            else:
                log(f"RECONCILE {sym}: state had a position, Alpaca has none -- dropping it")
                state["positions"].pop(sym, None)
        elif book and held:
            if abs(float(held["qty"]) - float(book.get("qty", 0))) / max(float(held["qty"]), 1e-9) > 0.02:
                log(f"RECONCILE {sym}: qty drift {book.get('qty')} -> {held['qty']}, trusting Alpaca")
                book["qty"] = float(held["qty"])

    # ---- per symbol ---------------------------------------------------------
    for sym in cfg["symbols"]:
        try:
            if dry_run:
                end = _now()
                hours = cfg["lookback_bars"] * (24 if tf == "1Day" else 4)
                raw = fetch_coinbase_history(sym, end - timedelta(days=hours // 24 + 15), end,
                                             granularity=3600, pause=0.05)
                bars = resample_ohlcv(raw, tf) if tf != "1Hour" else raw.iloc[:-1]
                source = "coinbase"
            else:
                bars, source = fetch_trend_bars(cfg, log, sym, tf, int(cfg["lookback_bars"]))
        except Exception as exc:
            status = getattr(exc, "status", None)
            brief = f"{sym} HTTP {status}" if status else f"{sym} {type(exc).__name__}"
            log(f"DATA ERROR {sym}: {exc} -- skipping this symbol this cycle")
            log.trend_status["errors"].append(brief)
            state.setdefault("errors", []).append(f"{today} {sym}: {exc}")
            rc = 1
            continue

        if len(bars) < 260:
            log(f"DATA {sym}: only {len(bars)} closed bars, need 260 -- skipping")
            log.trend_status["errors"].append(f"{sym} only {len(bars)} bars")
            rc = 1
            continue
        log.trend_status["bars"][sym] = len(bars)
        if source != "alpaca" and not dry_run:
            log.trend_status["fallback"] = True

        df = apply_strategy(rule_name or cfg["strategy"], bars, p)
        last_ts, row = df.index[-1], df.iloc[-1]
        close, atr_val, want = float(row["close"]), float(row["atr"]), int(row["want_long"])
        if rule_name:
            log(f"  RULE {rule_name}: want_long={want} expected_edge={rule_edge:.0f}bps "
                f"(unmeasured rule, engine flags only)")
        bar_age = (_now() - (last_ts.to_pydatetime() + timedelta(seconds=ALPACA_TF_SECONDS[tf]))).total_seconds() / 3600.0

        price = None
        if not dry_run:
            price = fetch_alpaca_latest_price(cfg["api_key"], cfg["api_secret"], sym)
        live_price = price if price else close

        seen_prices[sym] = live_price
        log(f"{sym}: last closed {tf} bar {last_ts:%Y-%m-%d %H:%MZ} close={close:,.2f} "
            f"live={live_price:,.2f} atr={atr_val:,.2f} want_long={want} bar_age={bar_age:.1f}h")

        book = state["positions"].get(sym)
        if book and not float(book.get("stop") or 0):
            book["stop"] = close - float(p.get("stop_atr", 2.5)) * atr_val
            log(f"  {sym}: derived stop for adopted position at ${book['stop']:,.2f}")

        if bar_age > float(cfg["max_bar_age_hours"]):
            log(f"  {sym}: data stale ({bar_age:.1f}h) -- no action")
            log.trend_status["errors"].append(f"{sym} stale {bar_age:.0f}h")
            rc = 1
            continue

        # ---- exits (always allowed, kill switch included) --------------------
        if book:
            stop = float(book.get("stop") or 0)
            reason = None
            if stop and live_price <= stop:
                reason = f"stop hit (live {live_price:,.2f} <= stop {stop:,.2f})"
            elif want == 0:
                reason = "signal exit (strategy no longer wants to be long)"
            if reason:
                if dry_run:
                    log(f"  WOULD EXIT {sym}: {reason}")
                    state["positions"].pop(sym, None)
                else:
                    qty = float(book["qty"])
                    log(f"  EXIT {sym} qty={qty}: {reason}")
                    try:
                        final = wait_for_fill(client, client.submit_order(sym, qty, "sell"), log)
                        log(f"  EXIT {sym} {final.get('id')} status={final.get('status')} "
                            f"px={final.get('filled_avg_price')}")
                    except AlpacaError as exc:
                        log(f"  EXIT {sym} FAILED: {exc} -- retrying next cycle")
                        state.setdefault("errors", []).append(f"{today} exit {sym}: {exc}")
                        continue
                    pnl_net = eng.net_pnl(book.get("entry_price"),
                                          final.get("filled_avg_price"), qty)
                    state["closed_trades"].append({
                        "symbol": sym, "qty": qty, "entry_price": book.get("entry_price"),
                        "exit_price": final.get("filled_avg_price"), "reason": reason,
                        "pnl_net": None if pnl_net is None else round(pnl_net, 2),
                        "cost_bps_round_trip": eng.costs.round_trip_bps,
                        "exit_at": _now().isoformat(timespec="seconds"),
                    })
                    state["closed_trades"] = state["closed_trades"][-200:]
                    state["positions"].pop(sym, None)
                    exited.append(sym)
                    eng.record_exit(sym, pnl_net)
                    log(f"  RESULT {sym}: "
                        f"{f'net ${pnl_net:,.2f}' if pnl_net is not None else 'net unknown'}"
                        f" after costs (engine streak={eng.ledger.get('consecutive_losses')})")
                state["last_bar"][sym] = last_ts.isoformat()
                continue
            log(f"  HOLD {sym}: in position, stop ${stop:,.2f}, live ${live_price:,.2f}")
            state["last_bar"][sym] = last_ts.isoformat()
            continue

        # ---- entries ---------------------------------------------------------
        if want != 1:
            log(f"  FLAT {sym}: no entry signal")
            state["last_bar"][sym] = last_ts.isoformat()
            continue

        if state["last_bar"].get(sym) == last_ts.isoformat():
            log(f"  FLAT {sym}: this bar's signal was already processed -- no duplicate order")
            continue
        if state.get("kill_switch_tripped"):
            log(f"  SKIP {sym}: kill switch active")
            state["last_bar"][sym] = last_ts.isoformat()
            continue
        if len(state["positions"]) >= int(cfg["max_open_positions"]):
            log(f"  SKIP {sym}: already at max_open_positions={cfg['max_open_positions']}")
            state["last_bar"][sym] = last_ts.isoformat()
            continue

        notional, risk_usd = eng.size_position(equity, live_price, float(p.get("stop_atr", 2.5)) * atr_val)
        stop = live_price - float(p.get("stop_atr", 2.5)) * atr_val
        if notional < float(cfg["min_notional_usd"]):
            log(f"  SKIP {sym}: sized ${notional:,.2f} below minimum ${cfg['min_notional_usd']}")
            state["last_bar"][sym] = last_ts.isoformat()
            continue

        allowed, why_not = guard.check_order(equity, state["positions"],
                                             {**seen_prices, sym: live_price}, sym, notional, cfg)
        if not allowed:
            log(f"  SKIP {sym}: exposure cap -- {why_not}")
            state["last_bar"][sym] = last_ts.isoformat()
            capped += 1
            continue

        cleared, engine_reason = eng.can_enter(
            sym, equity=equity, positions=state["positions"],
            prices={**seen_prices, sym: live_price}, notional=notional,
            stop_distance=float(p.get("stop_atr", 2.5)) * atr_val,
            expected_edge_bps=rule_edge, side="long")
        if not cleared:
            log(f"  SKIP {sym}: engine -- {engine_reason}")
            state["last_bar"][sym] = last_ts.isoformat()
            log.run_facts.setdefault("refused", []).append(f"{sym}: {engine_reason}")
            continue

        log(f"  ENTRY {sym}: notional=${notional:,.2f} stop=${stop:,.2f} "
            f"(risk {eng.effective_risk_pct}% = ${risk_usd:,.2f})")
        eng.note_entry(sym, risk_pct=eng.effective_risk_pct, notional=notional)

        if dry_run:
            state["positions"][sym] = {"qty": notional / live_price, "entry_price": live_price,
                                       "stop": stop, "notional": notional}
            state["last_bar"][sym] = last_ts.isoformat()
            entered.append(sym)
            continue

        # Mark the bar BEFORE the order goes out: a crash mid-flight means the
        # next run reconciles from Alpaca instead of firing a second order.
        state["last_bar"][sym] = last_ts.isoformat()
        state["pending"][sym] = {"at": _now().isoformat(timespec="seconds"), "notional": notional}
        save_state(state_file, state)
        try:
            final = wait_for_fill(client, client.submit_order(sym, round(notional / live_price, 9), "buy"), log)
            status = (final.get("status") or "").lower()
            log(f"  ENTRY {sym} {final.get('id')} status={status} "
                f"filled_qty={final.get('filled_qty')} px={final.get('filled_avg_price')}")
            if status == "filled":
                fill_px, fill_qty = float(final["filled_avg_price"]), float(final["filled_qty"])
                state["positions"][sym] = {
                    "qty": fill_qty, "entry_price": fill_px, "stop_atr": float(p.get("stop_atr", 2.5)),
                    "stop": fill_px - float(p.get("stop_atr", 2.5)) * atr_val,
                    "entry_at": _now().isoformat(timespec="seconds"),
                    "signal_bar": last_ts.isoformat(),
                }
                entered.append(sym)
            elif status in ("rejected", "canceled", "cancelled", "expired"):
                log(f"  ENTRY {sym} did not fill ({status}) -- nothing recorded")
            else:
                log(f"  ENTRY {sym} still {status}; next run reconciles from Alpaca")
        except AlpacaError as exc:
            log(f"  ENTRY {sym} FAILED: {exc} -- next run reconciles")
            state.setdefault("errors", []).append(f"{today} entry {sym}: {exc}")
        finally:
            state["pending"].pop(sym, None)
            save_state(state_file, state)

    state["errors"] = state.get("errors", [])[-50:]
    save_state(state_file, state)
    log.run_facts["refused_today"] = eng.refusals_today()
    log.trend_status["positions"] = len(state["positions"])
    exposure, worst_case = exposure_numbers(equity, state["positions"], seen_prices)
    log(f"RISK equity=${equity:,.2f} ({'SIMULATED paper' if dry_run else cfg['mode']}) "
        f"open_positions={len(state['positions'])}/{cfg['max_open_positions']} "
        f"exposure={exposure:.1f}% of equity worst_case_loss={worst_case:.1f}% of equity")
    if not dry_run:
        _record_daily(PAPER_DIR / "trend_equity.csv", today,
                      {"date": today, "equity": round(float(equity), 2),
                       "positions": len(state["positions"]),
                       "kill_switch": int(bool(state.get("kill_switch_tripped")))})
    log.run_facts.update({
        "equity": round(float(equity), 2), "peak_equity": round(float(peak_equity), 2),
        "kill_switch": bool(state.get("kill_switch_tripped")),
        "halted_reason": state.get("halted_reason"),
        "bars": int(sum((log.trend_status.get("bars") or {}).values())),
        "bar": max(state["last_bar"].values()) if state.get("last_bar") else None,
        "entered": entered, "exited": exited, "capped": capped,
        "trend_regime": "active" if log.trend_status.get("bars") else "warming",
    })
    log("cycle complete")
    return rc

# --------------------------------------------------------------------------- #
# PARALLEL PAPER SYSTEM: volatility-targeted, regime-filtered rotation
#
# This runs beside the single-asset engine on the same live prices, but as a
# SHADOW ledger: it never sends an order. Two strategies sharing one Alpaca
# account would fight over the same buying power, and each one's positions
# would corrupt the other's bookkeeping. So the rotation keeps its own account
# marked to live closes, and everything it does is written to paper/ where the
# workflow commits it back. That gives Jason two live curves on identical data
# without risking a single wrong order.
# --------------------------------------------------------------------------- #

PAPER_DIR = Path("paper")

ROTATION_DEFAULTS = {
    "enabled": True,
    "universe": ["BTC/USD", "ETH/USD", "SOL/USD", "LTC/USD", "XRP/USD", "BCH/USD",
                 "ADA/USD", "LINK/USD", "DOGE/USD", "DOT/USD", "AVAX/USD", "ATOM/USD",
                 "XLM/USD", "ETC/USD", "FIL/USD", "ALGO/USD", "UNI/USD", "AAVE/USD",
                 "MATIC/USD", "XTZ/USD"],
    "top_k": 10,
    "look": 30,
    "rebal": 7,
    "trend_n": 200,
    "vol_target": 0.20,
    "regime": True,
    "cost_bps": 25.0,
    "initial_equity": 10000.0,
}


def _record_daily(path: Path, day: str, row: dict) -> None:
    """One row per calendar day, replacing today's row on later runs.

    The cron fires every 10 minutes; a plain append would file 144 rows a day
    and every statistic computed from the curve would be wrong.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    header = list(row.keys())
    body = []
    if path.exists():
        lines = path.read_text().strip().splitlines()
        body = lines[1:] if lines else []
    values = day + "," + ",".join(str(row[h]) for h in header[1:])
    if body and body[-1].split(",")[0] == day:
        body[-1] = values
    else:
        body.append(values)
    _atomic_write_text(path, ",".join(header) + "\n" + "\n".join(body) + "\n")


def _load_curve(path: Path) -> pd.Series:
    if not path.exists():
        return pd.Series(dtype=float)
    rows = []
    for line in path.read_text().strip().splitlines()[1:]:
        parts = line.split(",")
        if len(parts) >= 2:
            try:
                ts = pd.Timestamp(parts[0])
                if ts.tzinfo is None:
                    ts = ts.tz_localize("UTC")   # CSV dates are UTC; month bounds are tz-aware
                rows.append((ts, float(parts[1])))
            except ValueError:
                continue
    if not rows:
        return pd.Series(dtype=float)
    s = pd.Series(dict(rows)).sort_index()
    return s[~s.index.duplicated(keep="last")]


def curve_stats(path: Path) -> dict:
    """Month-to-date return, drawdown from peak, and monthly hit rate."""
    eq = _load_curve(path)
    if len(eq) < 2:
        return {"mtd": None, "dd": None, "months_pos": None,
                "final": float(eq.iloc[-1]) if len(eq) else None, "points": len(eq)}
    now = _now()
    month_start = pd.Timestamp(now.replace(day=1, hour=0, minute=0, second=0, microsecond=0))
    before = eq[eq.index < month_start]
    base = float(before.iloc[-1]) if len(before) else float(eq.iloc[0])
    mtd = (float(eq.iloc[-1]) / base - 1.0) * 100.0 if base else 0.0
    dd = float((eq / eq.cummax() - 1.0).min()) * 100.0
    monthly = eq.resample("ME").last()
    if len(monthly):
        monthly.iloc[0] = base
    mr = monthly.pct_change().dropna()
    return {"mtd": round(mtd, 3), "dd": round(dd, 3),
            "months_pos": round(float((mr > 0).mean() * 100.0), 1) if len(mr) else None,
            "final": round(float(eq.iloc[-1]), 2), "points": len(eq)}


def rotation_weights(closes: pd.DataFrame, p: dict, diag: list | None = None) -> dict:
    """Target weights from the LAST CLOSED bar only -- strictly causal.

    `diag`, when passed, collects one line per symbol saying whether it
    qualified and why not, so a 0-holding rebalance is explainable in the log.
    """
    def note(msg: str) -> None:
        if diag is not None:
            diag.append(msg)

    look, top_k, trend_n = int(p["look"]), int(p["top_k"]), int(p["trend_n"])
    if len(closes) < max(trend_n, look + 1) + 1:
        note(f"no decision: {len(closes)} bars, need {max(trend_n, look + 1) + 1}")
        return {}
    if p.get("regime") and "BTC/USD" in closes.columns:
        btc = closes["BTC/USD"].dropna()
        if len(btc) < 200:
            note(f"no decision: BTC/USD has {len(btc)} bars, need 200 for the regime filter")
            return {}
        btc_ma = float(btc.rolling(200, min_periods=200).mean().iloc[-1])
        if float(btc.iloc[-1]) <= btc_ma:
            note(f"regime OFF: BTC/USD {float(btc.iloc[-1]):,.0f} is at/below its 200-day "
                 f"average {btc_ma:,.0f} -> sit in cash")
            note(f"regime gate blocks all {len(closes.columns)} symbols this cycle -- "
                 f"0 holdings is the filter working, not a data fault")
            return {}          # whole market in a downtrend: sit in cash
        note(f"regime ON: BTC/USD {float(btc.iloc[-1]):,.0f} above its 200-day "
             f"average {btc_ma:,.0f}")
    last = closes.iloc[-1]
    ret = last / closes.iloc[-look - 1] - 1.0
    above = last > closes.rolling(trend_n, min_periods=trend_n).mean().iloc[-1]
    above = above.reindex(ret.index).fillna(False).astype(bool)
    for sym in ret.index:
        if pd.isna(last[sym]) or pd.isna(ret[sym]):
            note(f"reject {sym}: no price / not enough history on the last closed bar")
        elif not bool(above[sym]):
            note(f"reject {sym}: below its {trend_n}-day average "
                 f"({float(ret[sym]) * 100:+.1f}% over {look}d)")
        else:
            note(f"qualify {sym}: {float(ret[sym]) * 100:+.1f}% over {look}d, "
                 f"above {trend_n}d")
    ranked = ret.where(above).dropna().sort_values(ascending=False)
    if ranked.empty:
        return {}
    picks = list(ranked.nlargest(top_k).index)
    for rank, sym in enumerate(ranked.index, start=1):
        if sym not in picks:
            note(f"reject {sym}: rank {rank} at {float(ranked[sym]) * 100:+.1f}% over {look}d, "
                 f"outside top {top_k}")
    scale = 1.0
    vt = p.get("vol_target")
    if vt:
        sub = closes[picks].tail(31).pct_change().dropna()
        if len(sub) > 5:
            vol = float(sub.mean(axis=1).std(ddof=0) * (365 ** 0.5))
            if vol > 0:
                scale = min(1.0, float(vt) / vol)
                note(f"vol scale {scale:.2f}: realised {vol * 100:.0f}% annualised vs "
                     f"target {float(vt) * 100:.0f}%")
    note(f"holds {len(picks)}/{len(closes.columns)} at {scale / len(picks) * 100:.1f}% of "
         f"equity each: {', '.join(picks)}")
    return {s: scale / len(picks) for s in picks}


def rotation_cycle(cfg: dict, log: Logger, dry_run: bool = False) -> None:
    p = {**ROTATION_DEFAULTS, **(cfg.get("rotation") or {})}
    if not p.get("enabled", True):
        log("ROTATION: disabled in config -- skipped")
        return
    out_dir = PAPER_DIR / "_dryrun" if dry_run else PAPER_DIR
    S = Path("state/dryrun_rotation.json") if dry_run else Path("state/shadow_rotation.json")
    st = json.loads(S.read_text()) if S.exists() else {}
    st.setdefault("cash", float(p["initial_equity"]))
    st.setdefault("positions", {})
    st.setdefault("last_rebalance", None)
    st.setdefault("turnover", 0.0)
    st.setdefault("rebalances", 0)

    closes = {}
    for sym in p["universe"]:
        try:
            end = _now()
            raw = fetch_coinbase_history(sym, end - timedelta(days=420), end,
                                         granularity=86400, pause=0.02)
            if len(raw) > 1:
                raw = raw.iloc[:-1]           # drop the still-forming bar
            if len(raw) >= 60:
                closes[sym] = raw["close"].astype(float)
        except Exception as exc:
            log(f"ROTATION data error {sym}: {str(exc)[:70]}")
    if len(closes) < 3:
        log("ROTATION: too little data this cycle -- skipped")
        log.failures.append("rotation:data")
        return
    panel = pd.DataFrame(closes).sort_index()
    px = panel.iloc[-1]
    today = _now().date().isoformat()

    last = st.get("last_rebalance")
    due = last is None or (_now().date() - datetime.fromisoformat(str(last)).date()).days >= int(p["rebal"])
    if due:
        diag: list[str] = []
        w = rotation_weights(panel, p, diag)
        for line in diag:
            log(f"ROTATION {line}")
        equity = st["cash"] + sum(v["qty"] * float(px[s]) for s, v in st["positions"].items()
                                  if s in px.index and pd.notna(px[s]))
        rate = float(p["cost_bps"]) / 10_000.0
        traded = 0.0
        for sym in panel.columns:
            if sym not in px.index or pd.isna(px[sym]):
                continue
            price = float(px[sym])
            held = float(st["positions"].get(sym, {}).get("qty", 0.0))
            delta = w.get(sym, 0.0) * equity - held * price
            if abs(delta) < max(1.0, equity * 0.002):
                continue
            if delta > 0:                                   # buy
                fee = delta * rate
                if delta + fee > st["cash"]:
                    delta = max(0.0, st["cash"] / (1.0 + rate))
                    fee = delta * rate
                if delta <= 0:
                    continue
                old_cost = st["positions"].get(sym, {}).get("cost", price)
                new_qty = held + delta / price
                st["positions"][sym] = {"qty": new_qty,
                                        "cost": (held * old_cost + delta) / new_qty}
                st["cash"] -= delta + fee
                traded += delta
            else:                                           # sell
                sell = min(-delta, held * price)
                if sell <= 0:
                    continue
                new_qty = held - sell / price
                st["cash"] += sell * (1.0 - rate)
                if new_qty <= 1e-9:
                    st["positions"].pop(sym, None)
                else:
                    st["positions"][sym]["qty"] = new_qty
                traded += sell
        st["turnover"] = float(st.get("turnover", 0.0)) + traded
        st["last_rebalance"] = today
        st["rebalances"] = int(st.get("rebalances", 0)) + 1
        log(f"ROTATION rebalance #{st['rebalances']}: {len(w)} holdings, "
            f"${traded:,.2f} traded, {int(p['rebal'])}-day cycle")
    else:
        log(f"ROTATION: holding, next rebalance after {last}")

    equity = st["cash"] + sum(v["qty"] * float(px[s]) for s, v in st["positions"].items()
                              if s in px.index and pd.notna(px[s]))
    S.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(S, json.dumps(st, indent=2, sort_keys=True, default=str))
    _record_daily(out_dir / "rotation_equity.csv", today,
                  {"date": today, "equity": round(equity, 2), "cash": round(st["cash"], 2),
                   "positions": len(st["positions"]),
                   "turnover": round(float(st["turnover"]), 2),
                   "rebalances": int(st["rebalances"])})
    log(f"ROTATION equity ${equity:,.2f} cash ${st['cash']:,.2f} "
        f"holdings {len(st['positions'])}/{len(p['universe'])}")
    log.run_facts["rot_regime"] = "active" if st["positions"] else "active-flat"
    log.run_facts["rot_equity"] = round(equity, 2)
    return panel


def write_summary(log: Logger) -> None:
    """One line Jason can read on his phone."""
    rot = curve_stats(PAPER_DIR / "rotation_equity.csv")
    trd = curve_stats(PAPER_DIR / "trend_equity.csv")

    status = getattr(log, "trend_status", {}) or {}

    def fmt(name: str, s: dict) -> str:
        if not s or s.get("mtd") is None:
            return f"{name} warming up"
        bits = [f"{name} {s['mtd']:+.2f}% MTD"]
        if s.get("dd") is not None:
            bits.append(f"DD {s['dd']:.1f}%")
        if s.get("months_pos") is not None:
            bits.append(f"{s['months_pos']:.0f}% months+")
        return " ".join(bits)

    def fmt_trend(s: dict) -> str:
        """A data fault and a quiet market must not read the same."""
        errs = status.get("errors") or []
        if errs:
            return "TREND DATA ERROR " + ", ".join(errs[:2])
        note = " (Coinbase fallback)" if status.get("fallback") else ""
        if not s or s.get("mtd") is None:
            bars = sum((status.get("bars") or {}).values())
            got = f"{bars} bars, flat" if bars else "no bars yet"
            return f"TREND warming up ({got}){note}"
        line = fmt("TREND", s)
        if not status.get("positions"):
            line += " flat"
        return line + note

    fails = list(dict.fromkeys(getattr(log, "failures", []) or []))
    suffix = f" | ERROR {','.join(fails[:3])}" if fails else ""
    n_refused = len((getattr(log, "run_facts", {}) or {}).get("refused") or [])
    guards = f" | guards {n_refused} refusal{'s' if n_refused != 1 else ''}" if n_refused else ""
    line = f"{_now():%Y-%m-%d} | {fmt('ROT', rot)} | {fmt_trend(trd)} | paper{suffix}{guards}"
    PAPER_DIR.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(PAPER_DIR / "summary.txt", line + "\n")
    for name, s in (("rotation", rot), ("trend", trd)):
        if s and s.get("mtd") is not None:
            _atomic_write_text(PAPER_DIR / f"{name}_stats.json",
                               json.dumps(s, indent=2, default=str))
    log(f"SUMMARY {line}")


CHAMPIONS_PATH = "champions.json"   # inside PAPER_DIR


def _champion_record(cfg: dict) -> dict:
    """The champion is whatever config.json runs. Its stats come from the report, not from hope."""
    return {
        "name": "trend_ema_live",
        "system": "trend",
        "config": (f"strategy={cfg.get('strategy')} params={json.dumps(cfg.get('params'), sort_keys=True)} "
                   f"symbols={','.join(cfg.get('symbols') or [])} {cfg.get('timeframe')} bars, "
                   f"risk {cfg.get('risk_per_trade_pct')}%/trade, max {cfg.get('max_open_positions')} positions, "
                   f"{cfg.get('max_position_pct')}% cap, {cfg.get('daily_loss_limit_pct')}% daily loss limit"),
        "measured": {
            "window": "out of sample on 1Day bars (research/results/report_income.md)",
            "cagr_pct": -0.55, "sharpe": 0.03, "max_dd_pct": -22.20,
            "months_pos_pct": 37.0, "trades_per_year": 81,
            "note": "the live lane is only barely different from zero; the forward paper "
                    "record is the real evidence",
        },
        "live_since": "2026-11-01",
    }


def _finish_bookkeeping(cfg: dict, log: Logger, rot_panel) -> None:
    """One journal line and one shadow step per scheduled run. Never places an order."""
    facts = getattr(log, "run_facts", {}) or {}
    try:
        state = load_state(STATE_PATH)
    except StateError:
        state = {}
    positions = state.get("positions") or {}

    if facts.get("kill_switch"):
        reason = f"halted: {facts.get('halted_reason')}"
    else:
        bits = []
        if facts.get("entered"):
            bits.append("opened " + ", ".join(facts["entered"]))
        if facts.get("exited"):
            bits.append("closed " + ", ".join(facts["exited"]))
        if facts.get("capped"):
            bits.append(f"{facts['capped']} order(s) refused by the exposure cap")
        if facts.get("refused"):
            bits.append("refused " + "; ".join(facts["refused"][:2]))
        if not bits:
            bits.append("holding, no new signal" if positions else "flat, no entry signal")
        reason = "; ".join(bits)

    rec = journal.build(
        run_id=log.run_id, at=_now().isoformat(timespec="seconds"), system="paper",
        bar=facts.get("bar"), bars=int(facts.get("bars") or 0),
        regime={"rot": facts.get("rot_regime") or "warming",
                "trend": facts.get("trend_regime") or "warming"},
        positions=positions, equity=float(facts.get("equity") or 0.0),
        peak_equity=facts.get("peak_equity"),
        kill_switch=bool(facts.get("kill_switch")), reason=reason)
    if journal.append(PAPER_DIR / "journal.jsonl", rec):
        log(f"JOURNAL {rec['bar'] or 'no-bar'} equity=${rec['equity']:,.2f} "
            f"kill_switch={rec['kill_switch']} reason={rec['reason']}")
    else:
        log(f"JOURNAL: bar {rec['bar'] or 'no-bar'} already recorded -- not appended again")

    shadow.write_champions(PAPER_DIR / CHAMPIONS_PATH, _champion_record(cfg))
    if rot_panel is not None:
        try:
            shadow.update(rot_panel, Path("state/shadow_challengers.json"),
                          PAPER_DIR / "challengers_equity.csv", _now().date().isoformat(),
                          rotation_weights, _record_daily, log=log)
        except Exception as exc:
            # A shadow lane must never take the live lane down with it.
            log(f"SHADOW failed: {type(exc).__name__}: {exc}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Alpaca crypto paper-trading bot")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--dry-run", action="store_true", help="public data, no keys, no orders")
    ap.add_argument("--restore-state", action="store_true",
                    help="put the last known-good state backup back, then exit")
    args = ap.parse_args(argv)

    run_id = _now().strftime("%Y%m%dT%H%M%SZ")
    log = Logger(run_id)
    if args.restore_state:
        try:
            log(restore_state(STATE_PATH))
        except StateError as exc:
            log(f"STATE ERROR: {exc}")
            log.flush()
            return 3
        log.flush()
        return 0
    try:
        cfg = load_config(args.config, require_keys=not args.dry_run)
    except SystemExit as exc:
        log(str(exc))
        log.flush()
        return 2
    log.register_secrets([cfg.get("api_key"), cfg.get("api_secret")])

    log(f"strategy={cfg['strategy']} params={json.dumps(cfg['params'], sort_keys=True)}")
    log(f"config={json.dumps(redact(cfg), sort_keys=True)}")
    if cfg["strategy"] in RESEARCH_ONLY:
        log(f"WARNING: '{cfg['strategy']}' LOST MONEY out of sample on both 1h and 4h bars "
            f"(research/results/report_income.md). It is registered for research only.")

    lock = Lock("state/dryrun.lock" if args.dry_run else "state/lock.json", run_id)
    if not args.dry_run:
        ok, why = lock.acquire()
        if not ok:
            log(f"SKIP: {why}")
            log.flush()
            return 0
    systems = [str(s) for s in cfg.get("systems", [cfg["strategy"]])]
    log(f"systems={systems}")
    try:
        rc = 0
        rot_panel = None
        if "rotation" in systems:
            try:
                rot_panel = rotation_cycle(cfg, log, dry_run=args.dry_run)
            except Exception as exc:
                # A research lane must never take the live lane down with it.
                log(f"ROTATION cycle FAILED: {type(exc).__name__}: {exc}")
                log.failures.append("rotation:crash")
        if any(s != "rotation" for s in systems):
            rc = cycle(cfg, log, dry_run=args.dry_run)
        if log.failures:
            rc = max(rc, 1)
        if not args.dry_run:
            write_summary(log)
            _finish_bookkeeping(cfg, log, rot_panel)
        return rc
    except StateError as exc:
        # Fail closed: no orders, a reason the owner can read, red in GitHub.
        log(f"STATE ERROR: {exc} -- no orders placed")
        log.failures.append("state:unreadable")
        if not args.dry_run:
            try:
                write_summary(log)          # the phone line must name the fault too
            except Exception:
                pass
        return 3
    finally:
        lock.release()
        log.flush()


if __name__ == "__main__":
    sys.exit(main())
