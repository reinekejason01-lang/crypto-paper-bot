"""Shared fixtures for the bot test suite.

The tests never touch the network and never touch the real Alpaca account:
market data, the broker client and the file paths are all replaced with fakes.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bot  # noqa: E402

PARAMS = {"fast": 12, "slow": 26, "trend_n": 200, "atr_n": 14, "stop_atr": 2.5}


def make_bars(n: int = 400, end=None, start: float = 20_000.0, drift: float = 0.004):
    """A clean uptrend: EMA12 > EMA26 and price > EMA200, so trend_ema wants long.

    Ends at today 00:00 UTC, i.e. the last bar is already closed, so bar_age is
    small and the run is not considered stale.
    """
    end = end or bot._now().replace(hour=0, minute=0, second=0, microsecond=0)
    idx = pd.date_range(end=end, periods=n, freq="1D", tz="UTC")
    close = start * np.cumprod(np.full(n, 1.0 + drift))
    open_ = np.concatenate([[start], close[:-1]])
    high = np.maximum(open_, close) * 1.005
    low = np.minimum(open_, close) * 0.995
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close,
                         "volume": np.full(n, 1_000.0)}, index=idx)


class FakeClient:
    """Stands in for AlpacaClient: records orders, never sends anything."""

    last: "FakeClient | None" = None
    instances: list["FakeClient"] = []
    default_equity = "100000"

    def __init__(self, key="k", secret="s", base_url=None, timeout=30):
        self.base_url = base_url or bot.BASE_URLS["paper"]
        self.orders: list[dict] = []
        self.equity = FakeClient.default_equity
        FakeClient.instances.append(self)
        self.open_positions: list[dict] = []
        self.fail_account = False
        self.fail_order: str | None = None
        FakeClient.last = self

    def account(self):
        if self.fail_account:
            raise bot.AlpacaError("account endpoint down")
        return {"equity": self.equity, "buying_power": self.equity}

    def positions(self):
        if self.fail_account:
            raise bot.AlpacaError("positions endpoint down")
        return self.open_positions

    def submit_order(self, symbol, qty, side, order_type="market", time_in_force="gtc"):
        if self.fail_order:
            raise bot.AlpacaError(self.fail_order)
        self.orders.append({"symbol": symbol, "qty": qty, "side": side})
        if side == "buy":
            return {"id": "o1", "status": "filled", "filled_qty": "0.1",
                    "filled_avg_price": "20000"}
        return {"id": "o2", "status": "filled", "filled_qty": str(qty),
                "filled_avg_price": "20000"}

    def get_order(self, order_id):
        return {"id": order_id, "status": "filled", "filled_qty": "0.1",
                "filled_avg_price": "20000"}

    def close_position(self, symbol):
        self.orders.append({"symbol": symbol, "side": "close"})
        return {}


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Run the bot inside a throwaway directory with fakes for everything external."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(bot, "STATE_PATH", tmp_path / "state" / "state.json")
    monkeypatch.setattr(bot, "LOG_PATH", tmp_path / "logs" / "bot.log")
    monkeypatch.setattr(bot, "PAPER_DIR", tmp_path / "paper")
    monkeypatch.setattr(bot, "AlpacaClient", FakeClient)
    monkeypatch.setattr(bot, "FakeClient", FakeClient, raising=False)
    FakeClient.last = None
    FakeClient.instances = []
    FakeClient.default_equity = "100000"
    (tmp_path / "state").mkdir()
    return tmp_path


@pytest.fixture
def market(monkeypatch):
    """Replace market data with a fixed panel; return a setter for the panel."""
    def _set(bars=False, price: float = 20_000.0, error: Exception | None = None):
        panel = make_bars() if bars is False else bars

        def fetch(cfg, log, symbol, timeframe, lookback):
            if error is not None:
                raise error
            return panel, "alpaca"
        monkeypatch.setattr(bot, "fetch_trend_bars", fetch)
        monkeypatch.setattr(bot, "fetch_alpaca_latest_price", lambda *a, **k: price)
    _set(make_bars())
    return _set


@pytest.fixture
def cfg():
    c = dict(bot.DEFAULTS)
    c.update({"mode": "paper", "base_url": bot.BASE_URLS["paper"],
              "api_key": "k", "api_secret": "s", "symbols": ["BTC/USD"],
              "params": dict(PARAMS)})
    return c


@pytest.fixture
def log():
    return bot.Logger("test-run")


def run_cycle(cfg, log, dry_run=False):
    return bot.cycle(cfg, log, dry_run=dry_run)


def all_orders() -> list[dict]:
    """Every order sent by any fake client in this test (clients are per-run)."""
    return [o for c in FakeClient.instances for o in c.orders]
