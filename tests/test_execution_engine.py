"""Every blocking rule in execution.py, including the negative cases.

Each test drives the real gate, not a copy of it. Where the rule is wired into
the daily cycle (the one-entry rule and the journal reason), the test runs the
cycle itself so the wiring is what gets proved.
"""

from __future__ import annotations

import copy
import json

import numpy as np
import pandas as pd
import pytest

import bot
import execution
import journal
from conftest import ROOT, make_bars

BASE_CFG = {
    "risk_per_trade_pct": 1.0,
    "max_position_pct": 25.0,
    "max_open_positions": 2,
    "daily_loss_limit_pct": 3.0,
    "engine": {},
}


def make_engine(equity=100_000.0, day="2026-12-07", cfg_over=None, state_over=None,
                engine_over=None, log=None):
    cfg = copy.deepcopy(BASE_CFG)
    cfg.update(cfg_over or {})
    cfg["engine"] = dict(engine_over or {})
    state = {"day_start_equity": equity, "positions": {}, "kill_switch_tripped": False}
    state.update(state_over or {})
    return execution.Engine(cfg, state, equity=equity, log=log, day=day), state


def attempt(eng, market="BTC/USD", equity=100_000.0, positions=None, prices=None,
            notional=10_000.0, **kw):
    return eng.can_enter(market, equity=equity, positions=positions or {},
                         prices=prices or {}, notional=notional,
                         stop_distance=200.0, **kw)


# --------------------------------------------------------------------------- #
# 1. one entry per market per session, ever
# --------------------------------------------------------------------------- #

def test_one_entry_per_market_per_session():
    eng, _ = make_engine()
    ok, why = attempt(eng)
    assert ok, why

    eng.note_entry("BTC/USD", risk_pct=1.0, notional=10_000.0)
    ok, why = attempt(eng)
    assert not ok
    assert "one entry per market per session" in why


def test_stopped_out_market_cannot_re_enter_the_same_session():
    eng, _ = make_engine()
    eng.note_entry("BTC/USD", risk_pct=1.0, notional=10_000.0)
    eng.record_exit("BTC/USD", -120.0)          # stopped out for a loss

    ok, why = attempt(eng)
    assert not ok, "a stopped-out market must not get a second attempt today"
    assert "revenge block" in why


def test_re_entry_is_blocked_even_after_a_winning_exit():
    eng, _ = make_engine()
    eng.note_entry("BTC/USD", risk_pct=1.0, notional=10_000.0)
    eng.record_exit("BTC/USD", +80.0)

    ok, why = attempt(eng)
    assert not ok
    assert "one entry per market per session" in why


def test_a_new_session_allows_one_entry_again():
    eng, state = make_engine()
    eng.note_entry("BTC/USD", risk_pct=1.0, notional=10_000.0)

    nxt = execution.Engine(eng.cfg, state, equity=100_000.0, day="2026-12-08")
    ok, why = attempt(nxt)
    assert ok, why


# --------------------------------------------------------------------------- #
# 2. revenge trading: the market, then the book
# --------------------------------------------------------------------------- #

def test_two_consecutive_losses_close_the_whole_book():
    eng, _ = make_engine()
    eng.note_entry("BTC/USD", risk_pct=1.0, notional=10_000.0)
    eng.record_exit("BTC/USD", -50.0)

    ok, why = attempt(eng, "ETH/USD")           # one loss is not a streak
    assert ok, why

    eng.note_entry("ETH/USD", risk_pct=1.0, notional=10_000.0)
    eng.record_exit("ETH/USD", -50.0)

    ok, why = attempt(eng, "SOL/USD")
    assert not ok, "two losses in a row must close the book"
    assert "cool-down" in why
    assert "2 consecutive" in eng.ledger["cooldown_reason"]


def test_a_win_resets_the_losing_streak():
    eng, _ = make_engine()
    eng.record_exit("BTC/USD", -50.0)
    eng.record_exit("ETH/USD", +90.0)
    assert eng.ledger["consecutive_losses"] == 0


# --------------------------------------------------------------------------- #
# 3. size never increases after a loss; no adding to a loser
# --------------------------------------------------------------------------- #

def test_risk_never_increases_after_a_loss():
    eng, _ = make_engine()
    eng.note_entry("BTC/USD", risk_pct=1.0, notional=10_000.0)
    eng.record_exit("BTC/USD", -50.0)
    assert eng.ledger["risk_cap_pct"] == pytest.approx(1.0)

    eng.cfg["risk_per_trade_pct"] = 5.0         # a config that asks for more risk
    _, risk_usd = eng.size_position(100_000.0, 20_000.0, 1_000.0)

    assert eng.effective_risk_pct == pytest.approx(1.0)
    assert risk_usd == pytest.approx(1_000.0), "risk must stay at the size that lost"


def test_notional_does_not_grow_after_a_loss():
    eng, _ = make_engine()
    before, _ = eng.size_position(100_000.0, 20_000.0, 1_000.0)

    eng.note_entry("BTC/USD", risk_pct=1.0, notional=before)
    eng.record_exit("BTC/USD", -300.0)
    after, _ = eng.size_position(98_000.0, 20_000.0, 1_000.0)

    assert after < before, f"size grew after a loss: {before} -> {after}"


def test_an_open_position_cannot_be_added_to():
    eng, _ = make_engine()
    ok, why = eng.can_add("BTC/USD")
    assert not ok
    assert "adding to an open position" in why

    held = {"BTC/USD": {"qty": 0.5, "entry_price": 20_000.0, "stop": 19_000.0}}
    ok, why = attempt(eng, positions=held, prices={"BTC/USD": 20_000.0})
    assert not ok
    assert "adding to an open position" in why


# --------------------------------------------------------------------------- #
# 4. fixed-fractional size + per-trade and total exposure caps
# --------------------------------------------------------------------------- #

def test_per_trade_notional_cap_binds():
    eng, _ = make_engine(engine_over={"max_notional_usd": 5_000.0})
    notional, _ = eng.size_position(100_000.0, 20_000.0, 10.0)   # tiny stop, huge qty
    assert notional == pytest.approx(5_000.0)


def test_total_exposure_cap_refuses_a_breaching_order():
    eng, _ = make_engine()
    held = {"ETH/USD": {"qty": 2.25, "entry_price": 20_000.0}}   # $45,000 = 45%
    ok, why = attempt(eng, positions=held, prices={"ETH/USD": 20_000.0})
    assert not ok
    assert "exposure cap" in why


def test_a_fixed_fraction_of_equity_reaches_the_stop():
    eng, _ = make_engine()
    notional, risk_usd = eng.size_position(100_000.0, 50_000.0, 2_500.0)
    qty = notional / 50_000.0
    assert qty * 2_500.0 == pytest.approx(risk_usd)
    assert risk_usd == pytest.approx(1_000.0)


# --------------------------------------------------------------------------- #
# 5. daily limit, weekly limit, kill switch
# --------------------------------------------------------------------------- #

def test_daily_loss_limit_blocks_entries():
    eng, _ = make_engine(equity=96_000.0, state_over={"day_start_equity": 100_000.0})
    ok, why = attempt(eng, equity=96_000.0)
    assert not ok
    assert "daily loss limit" in why


def test_weekly_loss_limit_blocks_a_flat_day():
    eng, _ = make_engine(equity=94_000.0)       # day start == equity: no daily loss
    eng.ledger["week_start_equity"] = 100_000.0

    ok, why = attempt(eng, equity=94_000.0)
    assert not ok, "the week's loss must block even when today is flat"
    assert "weekly loss limit" in why


def test_kill_switch_blocks_new_entries():
    eng, _ = make_engine(state_over={
        "kill_switch_tripped": True,
        "halted_reason": "drawdown kill switch: equity 12.10% under peak",
    })
    ok, why = attempt(eng)
    assert not ok
    assert "kill switch" in why
    assert "12.10%" in why


# --------------------------------------------------------------------------- #
# 6. cool-down after a defined drawdown or losing streak
# --------------------------------------------------------------------------- #

def test_cool_down_after_a_bad_day_names_the_reason():
    eng, _ = make_engine(equity=97_500.0, state_over={"day_start_equity": 100_000.0})
    ok, why = attempt(eng, equity=97_500.0)

    assert not ok
    assert "cool-down" in why
    assert "2.50% today" in eng.ledger["cooldown_reason"]
    assert eng.ledger["cooldown_until"] == "2026-12-09"

    # The next day is still inside the cool-down; the day after is not.
    nxt = execution.Engine(eng.cfg, eng.state, equity=97_500.0, day="2026-12-08")
    assert attempt(nxt, equity=97_500.0)[0] is False

    # By the day after the cool-down the bot has re-based the day's start.
    eng.state["day_start_equity"] = 97_500.0
    after = execution.Engine(eng.cfg, eng.state, equity=97_500.0, day="2026-12-09")
    assert attempt(after, equity=97_500.0)[0] is True


# --------------------------------------------------------------------------- #
# 7. costs are inside the engine
# --------------------------------------------------------------------------- #

def test_round_trip_cost_is_two_sides_plus_spread():
    costs = execution.Costs(fee_bps=25.0, slip_bps=5.0, spread_bps=4.0)
    assert costs.per_side_bps == pytest.approx(32.0)
    assert costs.round_trip_bps == pytest.approx(64.0)
    assert costs.round_trip_cost(10_000.0) == pytest.approx(64.0)


def test_edge_below_the_round_trip_cost_is_refused():
    eng, _ = make_engine()
    ok, why = attempt(eng, expected_edge_bps=10.0)
    assert not ok
    assert "below the 64 bps round-trip cost" in why


def test_edge_above_the_round_trip_cost_is_admitted():
    eng, _ = make_engine()
    ok, why = attempt(eng, expected_edge_bps=100.0)
    assert ok, why


def test_realised_pnl_is_net_of_costs():
    eng, _ = make_engine()
    gross = (110.0 - 100.0) * 10.0                     # $100
    fees = execution.Costs().round_trip_cost(100.0 * 10.0)
    assert eng.net_pnl(100.0, 110.0, 10.0) == pytest.approx(gross - fees)
    assert eng.net_pnl(100.0, 110.0, 10.0) < gross


def test_costs_out_of_proportion_to_risk_are_refused():
    eng, _ = make_engine()
    # 0.1% risk budget is $100; 25% of that is $25, and the round trip on a
    # $10,000 notional costs $64.
    eng.cfg["risk_per_trade_pct"] = 0.1
    eng.ledger["risk_cap_pct"] = 0.1
    ok, why = attempt(eng)
    assert not ok
    assert "round-trip cost" in why and "risk budget" in why


# --------------------------------------------------------------------------- #
# 8. shorts, and every refusal carries a reason
# --------------------------------------------------------------------------- #

def test_short_entries_are_refused_on_a_spot_account():
    eng, _ = make_engine()
    ok, why = attempt(eng, side="short")
    assert not ok
    assert "shorts are disabled" in why


def test_every_refusal_records_a_readable_reason():
    scenarios = [
        (make_engine(state_over={"kill_switch_tripped": True})[0], {}),
        (make_engine(equity=96_000.0, state_over={"day_start_equity": 100_000.0})[0],
         {"equity": 96_000.0}),
        (make_engine()[0], {"expected_edge_bps": 1.0}),
        (make_engine()[0], {"side": "short"}),
    ]
    for eng, kw in scenarios:
        ok, why = attempt(eng, **kw)
        assert not ok
        assert isinstance(why, str) and len(why) > 10
        assert eng.ledger["refusals"][-1]["reason"] == why
        assert eng.refusals_today()[-1] == why


# --------------------------------------------------------------------------- #
# 9. the engine is wired into the daily cycle
# --------------------------------------------------------------------------- #

def test_cycle_refuses_a_second_entry_and_the_journal_says_why(env, market, cfg, log):
    today = bot._now().date().isoformat()
    state = bot._empty_state()
    state.update({
        "day": today, "day_start_equity": 100_000.0, "peak_equity": 100_000.0,
        "engine": {"risk_cap_pct": 1.0,
                   "sessions": {today: {"BTC/USD": {"result": "win", "notional": 1_000.0,
                                                    "risk_pct": 1.0, "side": "long"}}}},
    })
    bot.STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    bot.STATE_PATH.write_text(json.dumps(state))
    market()

    rc = bot.cycle(cfg, log, dry_run=False)

    assert rc == 0
    assert bot.FakeClient.last.orders == [], "the engine must block the second entry"
    assert any("one entry per market per session" in line for line in log.lines)
    assert log.run_facts["refused"]

    bot._finish_bookkeeping(cfg, log, None)
    rec = journal.read(bot.PAPER_DIR / "journal.jsonl")[-1]
    assert "refused" in rec["reason"]
    assert "one entry per market per session" in rec["reason"]


def test_a_stop_exit_records_net_pnl_and_closes_that_market(env, market, cfg, log):
    """The exit path itself: net P&L is written, the session records the loss."""
    today = bot._now().date().isoformat()
    state = bot._empty_state()
    state.update({
        "day": today, "day_start_equity": 100_000.0, "peak_equity": 100_000.0,
        "positions": {"BTC/USD": {"qty": 1.0, "entry_price": 21_000.0,
                                   "stop": 20_500.0,
                                   "entry_at": bot._now().isoformat(timespec="seconds")}},
    })
    bot.STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    bot.STATE_PATH.write_text(json.dumps(state))
    market(price=20_000.0)                      # live price is through the stop

    rc = bot.cycle(cfg, log, dry_run=False)

    assert rc == 0
    assert any(o["side"] == "sell" for o in bot.FakeClient.last.orders)
    assert any("RESULT BTC/USD" in line and "net $" in line for line in log.lines)

    after = bot.load_state(bot.STATE_PATH)
    trade = after["closed_trades"][-1]
    assert trade["symbol"] == "BTC/USD"
    assert trade["pnl_net"] == pytest.approx(-1_134.4)   # -$1,000 gross, $134.40 costs
    assert trade["cost_bps_round_trip"] == pytest.approx(64.0)
    assert after["engine"]["sessions"][today]["BTC/USD"]["result"] == "loss"
    assert after["engine"]["consecutive_losses"] == 1


def test_engine_ledger_survives_a_save_and_reload(tmp_path):
    eng, state = make_engine()
    eng.note_entry("BTC/USD", risk_pct=1.0, notional=10_000.0)
    bot.save_state(tmp_path / "state.json", state)

    loaded = bot.load_state(tmp_path / "state.json")
    again = execution.Engine(eng.cfg, loaded, equity=100_000.0, day="2026-12-07")
    ok, why = attempt(again)
    assert not ok
    assert "one entry per market per session" in why


def test_summary_shows_the_number_of_refusals(env, market, cfg, log):
    today = bot._now().date().isoformat()
    state = bot._empty_state()
    state.update({"day": today, "day_start_equity": 100_000.0, "peak_equity": 100_000.0,
                  "engine": {"sessions": {today: {"BTC/USD": {"result": "win"}}}}})
    bot.STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    bot.STATE_PATH.write_text(json.dumps(state))
    market()

    bot.cycle(cfg, log, dry_run=False)
    bot.write_summary(log)

    line = (env / "paper" / "summary.txt").read_text()
    assert "guards 1 refusal" in line


# --------------------------------------------------------------------------- #
# 10. the plug-in point: ORB and CRT ship disabled
# --------------------------------------------------------------------------- #

def test_both_rule_flags_ship_off():
    cfg = json.loads((ROOT / "config.json").read_text())
    assert cfg["engine"]["strategies"] == {"orb": False, "crt": False}
    assert execution.active_strategy(cfg) is None


def test_a_single_flag_can_switch_one_rule_on():
    assert execution.active_strategy({"engine": {"strategies": {"orb": True}}}) == "orb"
    assert execution.active_strategy({"engine": {"strategies": {"crt": True}}}) == "crt"


def test_two_rules_on_at_once_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY_ID", "k")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "s")
    monkeypatch.delenv("BOT_MODE", raising=False)
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"engine": {"strategies": {"orb": True, "crt": True}}}))

    with pytest.raises(bot.ConfigError) as exc:
        bot.load_config(p)
    assert "at most one" in str(exc.value)


def test_an_unknown_rule_flag_is_a_config_error(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY_ID", "k")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "s")
    monkeypatch.delenv("BOT_MODE", raising=False)
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"engine": {"strategies": {"moon_shot": True}}}))

    with pytest.raises(bot.ConfigError) as exc:
        bot.load_config(p)
    assert "moon_shot" in str(exc.value)


def _orb_frame():
    idx = pd.date_range("2026-01-01 00:00", periods=20, freq="1h", tz="UTC")
    close = np.full(20, 100.0)
    high = np.full(20, 100.4)
    low = np.full(20, 99.6)
    high[:4], low[:4] = 100.5, 99.5            # opening range: 99.5 - 100.5
    close[10], high[10], low[10] = 101.5, 101.7, 100.2   # breakout close
    open_ = np.concatenate([[100.0], close[:-1]])
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close,
                         "volume": np.full(20, 1_000.0)}, index=idx)


def test_orb_enters_on_a_break_of_the_opening_range():
    df = bot.apply_strategy("orb", _orb_frame(), {"range_bars": 4, "atr_n": 2, "stop_atr": 1.0})
    assert df["want_long"].iloc[:10].sum() == 0
    assert df["want_long"].iloc[10] == 1
    assert df["want_long"].iloc[11] == 1, "the breakout is held, not re-entered"


def test_orb_does_not_signal_inside_the_range():
    frame = _orb_frame()
    frame.loc[frame.index[10], ["close", "high"]] = 100.2
    df = bot.apply_strategy("orb", frame, {"range_bars": 4, "atr_n": 2, "stop_atr": 1.0})
    assert df["want_long"].sum() == 0


def test_orb_never_signals_on_daily_bars():
    """One bar per session means the range can never form in time."""
    df = bot.apply_strategy("orb", make_bars(n=320, drift=0.01),
                            {"range_bars": 4, "atr_n": 14, "stop_atr": 1.0})
    assert df["want_long"].sum() == 0


def _crt_frame(n=300):
    idx = pd.date_range(end=bot._now().replace(hour=0, minute=0, second=0, microsecond=0),
                        periods=n, freq="1D", tz="UTC")
    close = np.full(n, 20_000.0)
    open_ = close.copy()
    high = close * 1.01
    low = close * 0.99
    i = n - 3
    open_[i], high[i], low[i], close[i] = 20_000.0, 20_400.0, 19_600.0, 20_000.0
    open_[i + 1], high[i + 1], low[i + 1], close[i + 1] = 19_700.0, 20_050.0, 19_300.0, 19_900.0
    open_[i + 2], high[i + 2], low[i + 2], close[i + 2] = 20_000.0, 20_600.0, 19_950.0, 20_500.0
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close,
                         "volume": np.full(n, 1_000.0)}, index=idx)


def test_crt_enters_after_a_sweep_and_a_reclaim():
    df = bot.apply_strategy("crt", _crt_frame(), {"atr_n": 14, "stop_atr": 1.5, "time_stop": 10})
    assert df["want_long"].iloc[-2] == 0
    assert df["want_long"].iloc[-1] == 1


def test_crt_does_not_signal_without_the_sweep():
    frame = _crt_frame()
    frame.iloc[-2, frame.columns.get_loc("low")] = 19_800.0     # no sweep below 19,600
    df = bot.apply_strategy("crt", frame, {"atr_n": 14, "stop_atr": 1.5, "time_stop": 10})
    assert df["want_long"].iloc[-1] == 0


@pytest.mark.parametrize("name,params", [
    ("orb", {"range_bars": 4, "atr_n": 14, "stop_atr": 1.0}),
    ("crt", {"atr_n": 14, "stop_atr": 1.5, "time_stop": 10}),
])
def test_rules_do_not_look_ahead(name, params):
    rng = np.random.default_rng(7)
    n = 400
    steps = 0.001 + 0.02 * np.sin(np.arange(n) / 7.0) + rng.normal(0, 0.01, n)
    close = 100.0 * np.cumprod(1.0 + steps)
    idx = pd.date_range(end=bot._now().replace(hour=0, minute=0, second=0, microsecond=0),
                        periods=n, freq="1D", tz="UTC")
    frame = pd.DataFrame({"open": np.concatenate([[100.0], close[:-1]]),
                          "high": close * 1.01, "low": close * 0.99, "close": close,
                          "volume": np.full(n, 1_000.0)}, index=idx)
    full = bot.apply_strategy(name, frame, params)["want_long"]

    for t in (200, 300, n - 1):
        part = bot.apply_strategy(name, frame.iloc[: t + 1], params)["want_long"]
        assert part.iloc[t] == full.iloc[t], f"{name} looks ahead at bar {t}"


def test_enabled_crt_rule_is_used_by_the_cycle(env, monkeypatch, cfg, log):
    panel = _crt_frame()
    monkeypatch.setattr(bot, "fetch_trend_bars", lambda *a, **k: (panel, "alpaca"))
    monkeypatch.setattr(bot, "fetch_alpaca_latest_price", lambda *a, **k: 20_500.0)
    cfg = dict(cfg, engine={"strategies": {"crt": True}})

    rc = bot.cycle(cfg, log, dry_run=False)

    assert rc == 0
    assert any("RULE crt" in line for line in log.lines)
    orders = [o for c in bot.FakeClient.instances for o in c.orders]
    assert len(orders) == 1 and orders[0]["side"] == "buy"
    book = bot.load_state(bot.STATE_PATH)["positions"]["BTC/USD"]
    assert book["stop"] < book["entry_price"]
