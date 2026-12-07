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
