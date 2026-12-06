"""Append-only daily journal for the paper bot.

One machine-readable JSON line per scheduled run, keyed on the closed bar the
run acted on. A retried or manually re-run job for the same bar appends nothing:
the key is already present, so the record cannot be double-counted.

Writes use the same discipline as the state file -- temp file, fsync, atomic
replace -- so a killed process leaves the previous journal intact rather than a
half-written line. Growth is bounded: only the last `max_lines` records are kept.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

#: Hard cap on journal size. At one record per day this is ~11 years of history;
#: at one per 10-minute run it is ~14 days. Either way the file cannot grow forever.
MAX_LINES = 4000


def read(path: str | Path) -> list[dict]:
    """Every record currently in the journal, oldest first. Bad lines are skipped."""
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def key_of(record: dict) -> tuple:
    """The idempotency key: one record per system per closed bar."""
    return (str(record.get("system") or "all"), str(record.get("bar") or ""))


def append(path: str | Path, record: dict, max_lines: int = MAX_LINES) -> bool:
    """Append `record` unless that (system, bar) is already present.

    Returns True when a line was written, False when the record was a replay.
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    existing = []
    if p.exists():
        existing = [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
    want = key_of(record)
    for line in existing:
        try:
            old = json.loads(line)
        except ValueError:
            continue
        if isinstance(old, dict) and key_of(old) == want:
            return False
    line = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
    kept = (existing + [line])[-int(max_lines):]
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(kept) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, p)
    return True


def build(*, run_id: str, at: str, system: str, bar: str | None, bars: int,
          regime: dict, positions: dict, equity: float, peak_equity: float | None,
          kill_switch: bool, reason: str) -> dict:
    """Shape one journal record. Extra keys are ignored by readers."""
    clean_positions = {
        sym: {"entry": book.get("entry_price"), "stop": book.get("stop"),
              "qty": book.get("qty")}
        for sym, book in (positions or {}).items()
    }
    return {
        "at": at,
        "run_id": run_id,
        "system": system,
        "bar": bar or "",
        "bars": int(bars),
        "regime": dict(regime or {}),
        "positions": clean_positions,
        "open_positions": len(clean_positions),
        "equity": round(float(equity), 2),
        "peak_equity": None if peak_equity is None else round(float(peak_equity), 2),
        "kill_switch": bool(kill_switch),
        "reason": reason,
    }
