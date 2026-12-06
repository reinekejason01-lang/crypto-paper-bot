"""Bad or stale market data means no orders, a named fault and a red run."""

from __future__ import annotations

from datetime import timedelta

import bot
from conftest import all_orders, make_bars


def test_stale_bars_produce_no_orders_and_a_red_run(env, market, cfg, log):
    old_end = bot._now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=10)
    market(make_bars(end=old_end))

    rc = bot.cycle(cfg, log, dry_run=False)

    assert rc == 1
    assert all_orders() == []
    assert any("data stale" in line for line in log.lines)
    assert log.trend_status["errors"], "a stale feed must be recorded as an error"
    bot.write_summary(log)
    summary = (env / "paper" / "summary.txt").read_text()
    assert "TREND DATA ERROR" in summary


def test_short_history_produces_no_orders(env, market, cfg, log):
    market(make_bars(n=100))
    rc = bot.cycle(cfg, log, dry_run=False)
    assert rc == 1
    assert all_orders() == []
    assert any("need 260" in line for line in log.lines)


def test_missing_feed_produces_no_orders(env, market, cfg, log):
    market(error=bot.DataError("Alpaca bars HTTP 503", 503))
    rc = bot.cycle(cfg, log, dry_run=False)
    assert rc == 1
    assert all_orders() == []
    assert any("DATA ERROR" in line for line in log.lines)


def test_account_failure_places_no_orders(env, market, cfg, log):
    market()
    bot.FakeClient.default_equity = "0"
    original = bot.FakeClient.account
    bot.FakeClient.account = lambda self: (_ for _ in ()).throw(bot.AlpacaError("account 503"))
    try:
        rc = bot.cycle(cfg, log, dry_run=False)
    finally:
        bot.FakeClient.account = original

    assert rc == 1
    assert all_orders() == []
    assert any("ACCOUNT ERROR" in line for line in log.lines)
    assert "alpaca:account" in log.failures


def test_one_bad_symbol_does_not_stop_the_other(env, market, cfg, log, monkeypatch):
    """Behaviour preservation: a single broken feed never blocked the healthy one."""
    cfg = dict(cfg, symbols=["BTC/USD", "ETH/USD"])

    def fetch(cfg_, log_, symbol, timeframe, lookback):
        if symbol == "ETH/USD":
            raise bot.DataError("ETH feed down", 500)
        return make_bars(), "alpaca"

    monkeypatch.setattr(bot, "fetch_trend_bars", fetch)
    monkeypatch.setattr(bot, "fetch_alpaca_latest_price", lambda *a, **k: 20_000.0)

    rc = bot.cycle(cfg, log, dry_run=False)

    assert rc == 1, "the run must be red because one feed failed"
    orders = all_orders()
    assert len(orders) == 1 and orders[0]["symbol"] == "BTC/USD"
