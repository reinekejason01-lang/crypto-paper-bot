"""Nothing may reach the live Alpaca endpoint without an explicit opt-in."""

from __future__ import annotations

import json

import pytest

import bot


def test_live_mode_without_allow_live_raises_config_error(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_MODE", "live")
    monkeypatch.delenv("ALLOW_LIVE", raising=False)
    monkeypatch.setenv("ALPACA_API_KEY_ID", "k")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "s")
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(json.dumps({"symbols": ["BTC/USD"]}))

    with pytest.raises(bot.ConfigError) as exc:
        bot.load_config(cfg_path, require_keys=True)
    assert "Refusing to run live" in str(exc.value)
    assert "ALLOW_LIVE=true" in str(exc.value)


def test_live_base_url_raises_even_if_config_is_bypassed(monkeypatch):
    monkeypatch.delenv("ALLOW_LIVE", raising=False)

    with pytest.raises(bot.AlpacaError) as exc:
        bot.AlpacaClient("k", "s", bot.BASE_URLS["live"])
    assert "LIVE" in str(exc.value)
    assert "ALLOW_LIVE=true" in str(exc.value)


def test_paper_base_url_proceeds(monkeypatch):
    monkeypatch.delenv("ALLOW_LIVE", raising=False)
    client = bot.AlpacaClient("k", "s", bot.BASE_URLS["paper"])
    assert client.base_url == bot.BASE_URLS["paper"]


def test_live_base_url_proceeds_with_explicit_opt_in(monkeypatch):
    monkeypatch.setenv("ALLOW_LIVE", "true")
    client = bot.AlpacaClient("k", "s", bot.BASE_URLS["live"])
    assert client.base_url == bot.BASE_URLS["live"]
