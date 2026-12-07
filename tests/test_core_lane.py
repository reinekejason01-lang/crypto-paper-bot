"""The core lane: one index, one buy a month, no sells.

These tests prove the four promises on the phone line: never double-buys in a
month, never sells, refuses a stale price instead of guessing, and cannot place
an order on any broker. They use only fakes -- no network, no Alpaca.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

import bot
import core_lane


def _cfg(**over):
    cfg = dict(bot.DEFAULTS)
    cfg["core"] = {"enabled": True, "ticker": "URTH", "monthly_usd": 1_000.0,
                   "cost_bps": 5.0, "max_price_age_days": 7}
    cfg["core"].update(over)
    return cfg


def _src(day="2026-12-03", price=100.0):
    return lambda ticker: (day, price)


def test_one_buy_per_month_even_if_the_run_repeats(tmp_path, log):
    cfg = _cfg()
    led = tmp_path / "core_ledger.json"
    first = core_lane.step(cfg, log, today=date(2026, 12, 3), ledger_path=led,
                           price_source=_src(price=100.0))
    assert first["action"] == "bought"

    # Same month, later day, a re-run of the workflow: no second buy.
    again = core_lane.step(cfg, log, today=date(2026, 12, 20), ledger_path=led,
                           price_source=_src("2026-12-19", 105.0))
    assert again["action"] == "marked"
    st = core_lane.load_ledger(led)
    assert st["buys"] == 1
    assert st["paid_in"] == pytest.approx(1_000.0)

    # A new month buys again, and only once.
    nxt = core_lane.step(cfg, log, today=date(2027, 1, 4), ledger_path=led,
                         price_source=_src("2027-01-04", 101.0))
    assert nxt["action"] == "bought"
    st = core_lane.load_ledger(led)
    assert st["buys"] == 2
    assert st["paid_in"] == pytest.approx(2_000.0)


def test_only_one_price_request_a_day(tmp_path, log):
    """The workflow fires every 10 minutes; the lane must not hammer the feed."""
    calls = []

    def counting(ticker):
        calls.append(ticker)
        return ("2026-12-03", 100.0)

    cfg, led = _cfg(), tmp_path / "l.json"
    core_lane.step(cfg, log, today=date(2026, 12, 3), ledger_path=led, price_source=counting)
    assert len(calls) == 1, "the buy day marks its own price"
    for _ in range(5):
        core_lane.step(cfg, log, today=date(2026, 12, 3), ledger_path=led,
                       price_source=counting)
    assert len(calls) == 1, "later runs on the same day must not fetch again"


def test_costs_are_charged_once_on_the_buy(tmp_path, log):
    led = tmp_path / "l.json"
    core_lane.step(_cfg(cost_bps=5.0), log, today=date(2026, 12, 3), ledger_path=led,
                   price_source=_src(price=100.0))
    st = core_lane.load_ledger(led)
    # 1000 paid, 0.50 fee, 999.50 / 100 = 9.995 units.
    assert st["units"] == pytest.approx(9.995)
    assert st["paid_in"] == pytest.approx(1_000.0)


def test_there_is_no_sell_path(tmp_path, log):
    """A crashing market changes the printed value and nothing else."""
    led = tmp_path / "l.json"
    core_lane.step(_cfg(), log, today=date(2026, 12, 3), ledger_path=led,
                   price_source=_src(price=100.0))
    crash = core_lane.step(_cfg(), log, today=date(2026, 12, 4), ledger_path=led,
                           price_source=_src("2026-12-04", 55.0))
    st = core_lane.load_ledger(led)
    assert st["units"] == pytest.approx(9.995), "units must not change on a fall"
    assert st["buys"] == 1
    assert crash["stats"]["gain_pct"] == pytest.approx(-45.03, abs=0.05)
    assert not hasattr(core_lane, "sell")


def test_stale_price_is_refused_on_a_buy_day(tmp_path, log):
    led = tmp_path / "l.json"
    out = core_lane.step(_cfg(max_price_age_days=3), log, today=date(2026, 12, 15),
                         ledger_path=led, price_source=_src("2026-12-03", 100.0))
    assert out["action"] == "stale"
    assert not led.exists(), "a stale price must not create a ledger or a buy"
    assert "core:stale" in log.failures
    assert any("stale" in ln for ln in log.lines)


def test_data_failure_on_a_buy_day_is_loud_but_harmless(tmp_path, log):
    def boom(ticker):
        raise core_lane.CoreError("network down")

    led = tmp_path / "l.json"
    out = core_lane.step(_cfg(), log, today=date(2026, 12, 3), ledger_path=led,
                         price_source=boom)
    assert out["action"] == "error"
    assert "core:data" in log.failures
    assert not led.exists()


def test_changing_the_fund_mid_ledger_is_refused(tmp_path, log):
    led = tmp_path / "l.json"
    core_lane.step(_cfg(ticker="URTH"), log, today=date(2026, 12, 3), ledger_path=led,
                   price_source=_src(price=100.0))
    out = core_lane.step(_cfg(ticker="QQQ"), log, today=date(2027, 1, 4), ledger_path=led,
                         price_source=_src("2027-01-04", 100.0))
    assert out["action"] == "refused"
    st = core_lane.load_ledger(led)
    assert st["ticker"] == "URTH" and st["buys"] == 1


def test_corrupt_ledger_fails_closed(tmp_path, log):
    led = tmp_path / "l.json"
    led.write_text("{not json")
    with pytest.raises(core_lane.CoreError):
        core_lane.step(_cfg(), log, today=date(2026, 12, 3), ledger_path=led,
                       price_source=_src())


@pytest.mark.parametrize("bad", [0, -100, 200_000])
 def test_absurd_monthly_amount_is_refused(bad):
    with pytest.raises(core_lane.CoreError):
        core_lane._params(_cfg(monthly_usd=bad))


def test_disabled_lane_does_nothing(tmp_path, log):
    led = tmp_path / "l.json"
    out = core_lane.step(_cfg(enabled=False), log, today=date(2026, 12, 3),
                         ledger_path=led, price_source=_src())
    assert out["action"] == "disabled"
    assert not led.exists()


def test_lane_builds_no_broker_client(env, market, cfg, log, monkeypatch):
    """Even switched on, the core lane cannot reach Alpaca or send an order."""
    cfg["core"] = {"enabled": True, "ticker": "URTH", "monthly_usd": 500.0,
                   "cost_bps": 5.0, "max_price_age_days": 30}
    monkeypatch.setattr(core_lane, "yahoo_close", _src("2026-12-03", 100.0))
    core_lane.step(cfg, log, ledger_path=env / "state" / "core.json")
    assert bot.FakeClient.instances == []
    assert not any(c.orders for c in bot.FakeClient.instances)


def test_daily_job_writes_the_ledger_and_the_phone_line(env, cfg, monkeypatch):
    """The shipped job: no Alpaca keys, no broker client, one readable line."""
    conf = {k: v for k, v in cfg.items() if k not in ("api_key", "api_secret", "base_url")}
    conf["core"] = {"enabled": True, "ticker": "URTH", "monthly_usd": 500.0,
                    "cost_bps": 5.0, "max_price_age_days": 30}
    (env / "config.json").write_text(json.dumps(conf))
    monkeypatch.delenv("ALPACA_API_KEY_ID", raising=False)
    monkeypatch.delenv("ALPACA_API_SECRET_KEY", raising=False)
    monkeypatch.setattr(core_lane, "yahoo_close", lambda t: ("2026-12-03", 100.0))

    rc = core_lane.main(["--config", "config.json", "--today", "2026-12-03"])

    assert rc == 0
    ledger = core_lane.load_ledger(env / "state" / "core_ledger.json")
    assert ledger["buys"] == 1 and ledger["ticker"] == "URTH"
    assert (env / "paper" / "core_equity.csv").exists()
    line = (env / "paper" / "core.txt").read_text().strip()
    assert line.startswith("2026-12-03 | CORE 1x $500 in")
    assert line.endswith("paper | next buy next month")
    assert bot.FakeClient.instances == [], "the plan lane must never build a broker client"


def test_daily_job_is_red_on_a_missed_buy_day(env, cfg, monkeypatch):
    conf = {k: v for k, v in cfg.items() if k not in ("api_key", "api_secret", "base_url")}
    conf["core"] = {"enabled": True, "ticker": "URTH", "monthly_usd": 500.0,
                    "cost_bps": 5.0, "max_price_age_days": 30}
    (env / "config.json").write_text(json.dumps(conf))

    def boom(ticker):
        raise core_lane.CoreError("feed down")

    monkeypatch.setattr(core_lane, "yahoo_close", boom)
    rc = core_lane.main(["--config", "config.json", "--today", "2026-12-03"])
    assert rc == 1, "a missed monthly buy must show up as a red run"
    assert (env / "paper" / "core.txt").read_text().startswith("2026-12-03 | CORE no buys yet")


def test_shipped_config_keeps_the_core_lane_off_and_the_guards_untouched():
    """The core lane is switched off in config, not deleted, and nothing widened."""
    from conftest import ROOT
    raw = json.loads((ROOT / "config.json").read_text())
    assert raw["mode"] == "paper"
    assert raw["core"]["enabled"] is False
    assert raw["systems"] == ["rotation"], \
        "the trend lane is off; the rotation lane is disabled by its own flag"
    assert raw["rotation"]["enabled"] is False
    assert raw["risk_per_trade_pct"] == 1.0, "risk settings must not be widened"
    assert raw["daily_loss_limit_pct"] == 3.0, "the kill switch must not be widened"
    assert raw["max_open_positions"] == 2
    assert raw["engine"]["weekly_loss_limit_pct"] == 5.0
    assert raw["engine"]["max_cost_pct_of_risk"] == 25.0
