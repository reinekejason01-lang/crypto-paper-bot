"""No key or secret may appear in a log line or in the repository."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import bot
from conftest import ROOT

KEY = "PKTESTONLY1234567890"
SECRET = "secretTESTonly0123456789abcdef"

# Shapes that would be a real credential if they ever appeared in a file.
PATTERNS = [
    r"APCA-API-KEY-ID['\"]?\s*[:=]\s*['\"]?[A-Z0-9]{12,}",
    r"APCA-API-SECRET-KEY['\"]?\s*[:=]\s*['\"]?[A-Za-z0-9/+=]{20,}",
    r"ALPACA_API_KEY_ID\s*[:=]\s*['\"]?[A-Za-z0-9]{12,}",
    r"ALPACA_API_SECRET_KEY\s*[:=]\s*['\"]?[A-Za-z0-9/+=]{20,}",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bAbpaca\b",
]

SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", "cache",
             "logs", "state", "tests", "_dryrun"}


def _files():
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in {".png", ".jpg", ".pyc", ".csv", ".json"} and "results" in path.parts:
            continue
        yield path


def test_logger_redacts_registered_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "LOG_PATH", tmp_path / "bot.log")
    log = bot.Logger("run")
    log.register_secrets([KEY, SECRET])

    log(f"connecting with key {KEY} and secret {SECRET}")
    log.flush()

    joined = "\n".join(log.lines) + (tmp_path / "bot.log").read_text()
    assert KEY not in joined
    assert SECRET not in joined
    assert "***REDACTED***" in joined


def test_repository_contains_no_key_shaped_strings():
    offenders = []
    for path in _files():
        try:
            text = path.read_text(errors="ignore")
        except OSError:
            continue
        for pattern in PATTERNS:
            for m in re.finditer(pattern, text):
                offenders.append(f"{path.relative_to(ROOT)}: {m.group(0)[:60]}")
    assert not offenders, "key-shaped strings found in the repo:\n" + "\n".join(offenders)


def test_env_file_is_ignored():
    out = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=ROOT)
    assert out.returncode == 0, ".env must be git-ignored"
    assert not (ROOT / ".env").exists(), "a real .env must never be committed"


def test_no_secret_values_in_shipped_workflows():
    text = (ROOT / ".github" / "workflows" / "bot.yml").read_text()
    assert "secrets.ALPACA_API_KEY_ID" in text     # reference only
    assert not re.search(r"AKIA[0-9A-Z]{16}", text)
    assert "Abpaca" not in text
