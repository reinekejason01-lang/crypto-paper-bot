"""Bad config must fail loudly at startup, before any data or order."""

from __future__ import annotations

import json

import pytest

import bot
from conftest import ROOT


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY_ID", "test-key")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "test-secret")
    monkeypatch.delenv("BOT_MODE", raising=False)
    monkeypatch.delenv("ALLOW_LIVE", raising=False)


def _write(tmp_path, payload):
    p = tmp_path / "config.json"
    p.write_text(json.dumps(payload))
    return p


def test_unknown_system_name_fails_loudly(tmp_path, keys):
    p = _write(tmp_path, {"systems": ["trend_ema", "moon_shot"]})
    with pytest.raises(bot.ConfigError) as exc:
        bot.load_config(p)
    assert "moon_shot" in str(exc.value)
    assert "Nothing was traded" in str(exc.value)


def test_negative_risk_fails_loudly(tmp_path, keys):
    p = _write(tmp_path, {"risk_per_trade_pct": -5})
    with pytest.raises(bot.ConfigError) as exc:
        bot.load_config(p)
    assert "risk_per_trade_pct" in str(exc.value)


def test_zero_risk_fails_loudly(tmp_path, keys):
    p = _write(tmp_path, {"risk_per_trade_pct": 0})
    with pytest.raises(bot.ConfigError):
        bot.load_config(p)


def test_missing_credentials_fail_loudly(tmp_path, monkeypatch):
    monkeypatch.delenv("ALPACA_API_KEY_ID", raising=False)
    monkeypatch.delenv("ALPACA_API_SECRET_KEY", raising=False)
    p = _write(tmp_path, {})
    with pytest.raises(bot.ConfigError) as exc:
        bot.load_config(p, require_keys=True)
    assert "Missing Alpaca credentials" in str(exc.value)


def test_unknown_strategy_fails_loudly(tmp_path, keys):
    p = _write(tmp_path, {"strategy": "crystal_ball"})
    with pytest.raises(bot.ConfigError):
        bot.load_config(p)


def test_missing_required_param_fails_loudly(tmp_path, keys):
    p = _write(tmp_path, {"strategy": "trend_ema", "params": {"fast": 12}})
    with pytest.raises(bot.ConfigError) as exc:
        bot.load_config(p)
    assert "slow" in str(exc.value) and "trend_n" in str(exc.value)


def test_shipped_config_still_loads(keys):
    """The config the bot actually runs must pass every new check unchanged."""
    cfg = bot.load_config(ROOT / "config.json", require_keys=True)
    assert cfg["strategy"] == "trend_ema"
    assert cfg["systems"] == ["rotation"]
    assert cfg["risk_per_trade_pct"] == 1.0
    assert cfg["max_position_pct"] == 25.0
    assert cfg["max_open_positions"] == 2
    assert cfg["daily_loss_limit_pct"] == 3.0
    assert cfg["mode"] == "paper"


def test_shipped_config_trades_nitro_and_nothing_else(keys):
    """One lane on. The others are switched off in config, not deleted."""
    cfg = bot.load_config(ROOT / "config.json", require_keys=True)
    assert cfg["nitro"]["enabled"] is True
    assert cfg["nitro"]["mode"] == "measure"
    assert cfg["core"]["enabled"] is False
    assert cfg["rotation"]["enabled"] is False
    assert cfg["orb_crt"]["enabled"] is False
