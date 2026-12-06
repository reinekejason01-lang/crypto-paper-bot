"""Drawdown kill-switch, exposure cap, daily journal and shadow challengers.

Each test drives the real code paths (cycle / rotation_cycle / _finish_bookkeeping)
with the fakes from conftest, so what is proved here is the shipped behaviour.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

import bot
import guard
import journal
import shadow


def all_orders() -> list[dict]:
    """Every order any fake client sent. Uses bot.FakeClient, which the env fixture installs."""
    return [o for c in bot.FakeClient.instances for o in c.orders]


def _seed(path, **over):
    st = bot._empty_state()
    st.update({"day": bot._now().date().isoformat(), "day_start_equity": 100_000.0,
               "peak_equity": 100_000.0})
    st.update(over)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(st))


# --------------------------------------------------------------------------- #
# 1. kill switch trips at the threshold and not before
# --------------------------------------------------------------------------- #

def test_drawdown_kill_switch_trips_past_the_threshold(env, market, cfg, log):
    equity = 87_900.0                       # 12.10% under peak, inside the 3% daily limit
    _seed(bot.STATE_PATH, day_start_equity=equity)
    bot.FakeClient.default_equity = str(equity)
    market()

    rc = bot.cycle(cfg, log, dry_run=False)

    state = bot.load_state(bot.STATE_PATH)
    assert state["kill_switch_tripped"] is True
    assert "drawdown kill switch" in state["halted_reason"]
    assert "12.10%" in state["halted_reason"]
    assert bot.FakeClient.last.orders == [], "no new position may open after the halt"
    assert any("DRAWDOWN HALT" in line for line in log.lines)
    assert rc == 0


def test_drawdown_below_the_threshold_still_trades(env, market, cfg, log):
    equity = 88_500.0                       # 11.50% under peak -- inside the 12% limit
    _seed(bot.STATE_PATH, day_start_equity=equity)
    bot.FakeClient.default_equity = str(equity)
    market()

    bot.cycle(cfg, log, dry_run=False)

    state = bot.load_state(bot.STATE_PATH)
    assert state["kill_switch_tripped"] is False
    assert state["halted_reason"] is None
    assert len(bot.FakeClient.last.orders) == 1, "a position should still open below the limit"


# --------------------------------------------------------------------------- #
# 2. fail closed when the book cannot be trusted
# --------------------------------------------------------------------------- #

def test_unreadable_peak_refuses_to_trade_and_exits_three(env, market, cfg):
    (env / "state").mkdir(exist_ok=True)
    (env / "state" / "dryrun_state.json").write_text(json.dumps({
        "version": bot.STATE_VERSION, "peak_equity": "not-a-number",
        "positions": {}, "last_bar": {}, "day": bot._now().date().isoformat(),
    }))
    market()

    rc = bot.main(["--dry-run"])

    assert rc == 3, f"expected fail-closed exit 3, got {rc}"
    assert all_orders() == []
    text = (env / "logs" / "bot.log").read_text()
    assert "STATE ERROR" in text and "peak equity" in text


def test_guard_read_peak_raises_on_a_bad_value():
    with pytest.raises(guard.GuardError):
        guard.read_peak({"peak_equity": -5}, 100.0)
    with pytest.raises(guard.GuardError):
        guard.read_peak({"peak_equity": "lots"}, 100.0)


# --------------------------------------------------------------------------- #
# 3. the exposure cap refuses a breaching order
# --------------------------------------------------------------------------- #

def test_exposure_cap_refuses_a_breaching_order(env, market, cfg, log):
    equity = 100_000.0
    # One position already worth 49% of equity with a tight stop, so the gross
    # exposure test is what bites -- not the worst-case loss test, and not the
    # max_open_positions slot check.
    _seed(bot.STATE_PATH, positions={
        "ETH/USD": {"qty": 2.45, "entry_price": 19_900.0, "stop": 19_900.0},
    })
    bot.FakeClient.default_equity = str(equity)
    market(price=20_000.0)

    bot.cycle(cfg, log, dry_run=False)

    assert bot.FakeClient.last.orders == [], f"capped order must not be sent: {bot.FakeClient.last.orders}"
    assert any("exposure cap" in line for line in log.lines)
    state = bot.load_state(bot.STATE_PATH)
    assert "BTC/USD" not in state["positions"]


def test_exposure_cap_admits_an_order_inside_the_frame(env, market, cfg, log):
    equity = 100_000.0
    _seed(bot.STATE_PATH)
    bot.FakeClient.default_equity = str(equity)
    market(price=20_000.0)

    bot.cycle(cfg, log, dry_run=False)

    assert len(bot.FakeClient.last.orders) == 1
    assert not any("exposure cap" in line for line in log.lines)


def test_caps_come_from_the_declared_risk_frame(cfg):
    gross, risk = guard.caps(cfg)
    assert gross == pytest.approx(cfg["max_open_positions"] * cfg["max_position_pct"])   # 2 x 25% = 50%
    assert risk == pytest.approx(cfg["daily_loss_limit_pct"])                           # 3% daily limit


def test_worst_case_loss_cap_refuses_a_wide_stop(env, market, cfg, log):
    """A position with a stop 3% away already uses the whole daily limit; no new trade."""
    _seed(bot.STATE_PATH, positions={
        "ETH/USD": {"qty": 1.0, "entry_price": 20_000.0, "stop": 17_000.0},
    })
    bot.FakeClient.default_equity = "100000"
    market(price=20_000.0)

    bot.cycle(cfg, log, dry_run=False)

    assert bot.FakeClient.last.orders == [], "a 4% worst case must be refused"
    assert any("worst-case loss" in line for line in log.lines)


# --------------------------------------------------------------------------- #
# 4. journal: one line per bar, atomic, bounded
# --------------------------------------------------------------------------- #

def test_journal_is_idempotent_for_a_replayed_bar(env, market, cfg, log):
    _seed(bot.STATE_PATH)
    market()
    bot.cycle(cfg, log, dry_run=False)
    bot._finish_bookkeeping(cfg, log, None)

    first = journal.read(env / "paper" / "journal.jsonl")
    assert len(first) == 1
    bar = first[0]["bar"]
    assert bar, "the record must name the closed bar it relates to"

    # Same bar again, as a retried or manually re-run job would.
    log2 = bot.Logger("retry")
    bot.cycle(cfg, log2, dry_run=False)
    bot._finish_bookkeeping(cfg, log2, None)

    second = journal.read(env / "paper" / "journal.jsonl")
    assert len(second) == 1, f"replay must not double-append: {second}"
    assert any("already recorded" in line for line in log2.lines)


def test_journal_record_has_every_required_field(env, market, cfg, log):
    _seed(bot.STATE_PATH)
    market()
    bot.cycle(cfg, log, dry_run=False)
    bot._finish_bookkeeping(cfg, log, None)

    rec = journal.read(env / "paper" / "journal.jsonl")[0]
    for field in ("at", "bars", "regime", "positions", "equity", "peak_equity",
                  "kill_switch", "reason"):
        assert field in rec, f"missing {field}"
    assert rec["regime"]["trend"] in ("active", "warming")
    assert rec["bars"] > 0
    assert rec["peak_equity"] == pytest.approx(100_000.0)
    assert rec["kill_switch"] is False
    assert isinstance(rec["reason"], str) and rec["reason"]


def test_journal_is_bounded(tmp_path):
    path = tmp_path / "j.jsonl"
    for i in range(12):
        journal.append(path, {"system": "paper", "bar": f"bar{i}", "equity": i}, max_lines=5)
    recs = journal.read(path)
    assert [r["bar"] for r in recs] == [f"bar{i}" for i in range(7, 12)]


def test_journal_stamps_the_halt_reason(env, market, cfg, log):
    equity = 80_000.0
    _seed(bot.STATE_PATH, peak_equity=100_000.0, day_start_equity=equity)
    bot.FakeClient.default_equity = str(equity)
    market()
    bot.cycle(cfg, log, dry_run=False)
    bot._finish_bookkeeping(cfg, log, None)

    rec = journal.read(env / "paper" / "journal.jsonl")[0]
    assert rec["kill_switch"] is True
    assert "drawdown kill switch" in rec["reason"]


# --------------------------------------------------------------------------- #
# 5. shadow challengers: zero orders, dry run untouched
# --------------------------------------------------------------------------- #

def _coinbase_bars(symbol, start, end, granularity=86400, pause=0.0):
    idx = pd.date_range(end=bot._now().replace(hour=0, minute=0, second=0, microsecond=0),
                        periods=320, freq="1D", tz="UTC")
    t = np.arange(len(idx))
    close = 100.0 * np.cumprod(np.full(len(idx), 1.004))
    return pd.DataFrame({"open": close, "high": close * 1.01, "low": close * 0.99,
                         "close": close, "volume": np.full(len(idx), 1.0)}, index=idx)


def test_shadow_places_zero_orders_and_records_what_it_would_hold(env, monkeypatch, cfg, log):
    monkeypatch.setattr(bot, "fetch_coinbase_history", _coinbase_bars)
    panel = bot.rotation_cycle(cfg, log, dry_run=False)
    assert panel is not None
    bot._finish_bookkeeping(cfg, log, panel)

    assert bot.FakeClient.instances == [], "the shadow lane must never build a broker client"
    assert all_orders() == []

    champs = json.loads((env / "paper" / "champions.json").read_text())
    assert champs["champion"]["name"] == "trend_ema_live"
    assert "promotion_rule" in champs and champs["promotion_rule"]["automatic_promotion"] is False
    assert set(champs["challengers"]) == set(shadow.CHALLENGERS)

    ledger = json.loads((env / "state" / "shadow_challengers.json").read_text())
    assert ledger["rebalances"] >= 1
    assert (env / "paper" / "challengers_equity.csv").exists()

    rec = journal.read(env / "paper" / "journal.jsonl")[0]
    assert rec["regime"]["rot"] in ("active", "active-flat")


def test_shadow_is_deterministic_for_the_same_panel(env, monkeypatch, cfg, log):
    monkeypatch.setattr(bot, "fetch_coinbase_history", _coinbase_bars)
    panel = bot.rotation_cycle(cfg, log, dry_run=False)
    bot._finish_bookkeeping(cfg, log, panel)
    first = (env / "paper" / "challengers_equity.csv").read_text()

    # Replaying the same bar must not re-trade: the ledger keeps its rebalance date.
    log2 = bot.Logger("replay")
    panel2 = bot.rotation_cycle(cfg, log2, dry_run=False)
    bot._finish_bookkeeping(cfg, log2, panel2)
    second = (env / "paper" / "challengers_equity.csv").read_text()

    assert first == second, "a replayed bar must produce identical shadow output"


def test_dry_run_stays_byte_identical(env, market, cfg):
    """No journal, no shadow, no extra lines, no orders -- nothing new in a dry run."""
    market()
    rc = bot.main(["--dry-run"])

    assert rc == 0
    assert all_orders() == []
    assert not (env / "paper" / "journal.jsonl").exists()
    assert not (env / "paper" / "challengers_equity.csv").exists()
    assert not (env / "state" / "shadow_challengers.json").exists()
    lines = (env / "logs" / "bot.log").read_text().splitlines()
    assert not any("JOURNAL" in ln or "SHADOW" in ln for ln in lines)
    assert any("DRY RUN: no Alpaca calls" in ln for ln in lines)
    assert any("cycle complete" in ln for ln in lines)
