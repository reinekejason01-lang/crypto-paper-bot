"""State must fail closed, back itself up, and restore from that backup."""

from __future__ import annotations

import json

import pytest

import bot


def _good_state(**over):
    st = bot._empty_state()
    st.update({"day": "2026-01-01", "day_start_equity": 100_000.0})
    st.update(over)
    return st


@pytest.mark.parametrize("payload", [
    "{not json",
    '{"version": 1, "positions": {',          # truncated mid-write
    "[1, 2, 3]",                              # wrong type
    '{"version": 99, "positions": {}}',       # future schema
    '{"version": "1"}',                       # version wrong type
])
def test_corrupt_state_raises_instead_of_guessing(tmp_path, payload):
    p = tmp_path / "state.json"
    p.write_text(payload)
    with pytest.raises(bot.StateError):
        bot.load_state(p)


def test_missing_state_file_is_a_clean_start(tmp_path):
    st = bot.load_state(tmp_path / "nope.json")
    assert st["positions"] == {} and st["kill_switch_tripped"] is False


def test_corrupt_state_refuses_to_trade_and_exits_nonzero(env, market, cfg):
    """End-to-end: a broken state file stops the CLI before any order."""
    (env / "state").mkdir(exist_ok=True)
    (env / "state" / "dryrun_state.json").write_text('{"version": 1, "positions"')

    rc = bot.main(["--dry-run"])

    assert rc == 3, f"expected fail-closed exit 3, got {rc}"
    assert all_orders() == []
    assert any("STATE ERROR" in line for line in open(env / "logs" / "bot.log").read().splitlines())


def test_save_keeps_previous_state_as_backup(tmp_path):
    p = tmp_path / "state" / "state.json"
    bot.save_state(p, _good_state(day="2026-01-01"))
    bot.save_state(p, _good_state(day="2026-01-02"))

    backup = p.with_name("state.backup.json")
    assert backup.exists()
    assert json.loads(backup.read_text())["day"] == "2026-01-01"
    assert json.loads(p.read_text())["day"] == "2026-01-02"


def test_restore_brings_the_backup_back(tmp_path):
    p = tmp_path / "state" / "state.json"
    bot.save_state(p, _good_state(day="2026-01-01"))
    bot.save_state(p, _good_state(day="2026-01-02"))
    p.write_text("{corrupt")

    msg = bot.restore_state(p)
    assert "STATE RESTORED" in msg
    assert json.loads(p.read_text())["day"] == "2026-01-01"


def test_restore_without_backup_fails_loudly(tmp_path):
    with pytest.raises(bot.StateError):
        bot.restore_state(tmp_path / "state" / "state.json")


def test_write_is_atomic_old_file_survives_a_failed_replace(tmp_path, monkeypatch):
    p = tmp_path / "state" / "state.json"
    bot.save_state(p, _good_state(day="2026-01-01"))
    before = p.read_text()

    def boom(*a, **k):
        raise OSError("killed before rename")

    monkeypatch.setattr(bot.os, "replace", boom)
    with pytest.raises(OSError):
        bot.save_state(p, _good_state(day="2026-01-02"), keep_backup=False)

    assert p.read_text() == before, "a failed write must leave the previous state intact"


def all_orders():
    return [o for c in bot.FakeClient.instances for o in c.orders]
