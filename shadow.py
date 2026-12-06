"""Shadow-mode challengers: what they would hold and earn, with no orders.

The live champion is whatever config.json runs. The challengers below are the
two rotation variants that have already been measured; this module marks them
forward on the same closed bars and writes the result to paper/ so the forward
record can be compared with the champion's.

It never constructs a broker client and never submits anything. Everything here
is arithmetic on last-closed-bar prices plus a local ledger file.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

#: Challenger definitions. `ready` means already measured and eligible to be
#: tracked; the promotion rule in paper/champions.json governs what may follow.
CHALLENGERS = {
    "rot_daily_k5_l30": {
        "params": {"look": 30, "top_k": 5, "rebal": 1, "trend_n": 200,
                   "vol_target": 0.20, "regime": True, "cost_bps": 25.0,
                   "initial_equity": 10_000.0},
        "measured": {"cagr_pct": 16.54, "sharpe": 0.56, "months_pos_pct": 39.1,
                     "note": "out of sample 2023-01..2026-11; negative at 100 bps round trip"},
        "shadow_since": None,
    },
    "rot_weekly": {
        "params": {"look": 30, "top_k": 10, "rebal": 7, "trend_n": 200,
                   "vol_target": 0.20, "regime": True, "cost_bps": 25.0,
                   "initial_equity": 10_000.0},
        "measured": {"cagr_pct": 7.53, "sharpe": 0.50, "months_pos_pct": 39.1,
                     "note": "out of sample 2023-01..2026-11; 5.52% at 100 bps round trip"},
        "shadow_since": None,
    },
}

PROMOTION_RULE = {
    "who_decides": "the owner, explicitly -- never the bot, and never a scheduled run",
    "minimum_shadow_days": 180,
    "minimum_closed_trades": 20,
    "beat_by_sharpe": 0.25,
    "condition": ("a challenger may replace the champion only after at least 180 days of "
                  "shadow records and 20 rebalances, during which its forward Sharpe exceeds "
                  "the champion's forward Sharpe measured over the same window by at least 0.25 "
                  "with the same cost assumption"),
    "revert_rule": ("if a promoted challenger's forward drawdown exceeds 12% from its own peak, "
                    "or its forward Sharpe over any 90-day window falls below zero, it reverts "
                    "to the previous champion at the next scheduled run after the owner confirms"),
    "automatic_promotion": False,
    "automatic_revert": False,
    "note": ("the bot writes measurements only; changing the champion is a config.json edit "
             "made by the owner after reading them"),
}


def write_champions(path: str | Path, champion: dict) -> None:
    """Create paper/champions.json if it is missing. Existing file is never overwritten."""
    p = Path(path)
    if p.exists():
        return
    payload = {"schema": 1, "champion": champion, "challengers": CHALLENGERS,
               "promotion_rule": PROMOTION_RULE}
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, p)


def _mark(cash: float, positions: dict, px) -> float:
    total = cash
    for sym, book in positions.items():
        price = px.get(sym)
        if price is not None and price == price:          # not NaN
            total += float(book["qty"]) * float(price)
    return total


def update(panel, ledger_path: str | Path, csv_path: str | Path, today: str,
           weights_fn, record_fn, name: str = "rot_daily_k5_l30",
           days_due=None, log=None) -> dict:
    """One shadow step for one challenger. Returns what it would hold and earn.

    `weights_fn(panel, params)` must return {symbol: weight} using only the last
    closed bar (it is the bot's own rotation_weights, so the rules are identical).
    `record_fn(path, day, row)` is the bot's one-row-per-day CSV writer.
    """
    spec = CHALLENGERS[name]
    p = dict(spec["params"])
    L = Path(ledger_path)
    st = json.loads(L.read_text()) if L.exists() else {}
    st.setdefault("cash", float(p["initial_equity"]))
    st.setdefault("positions", {})
    st.setdefault("last_rebalance", None)
    st.setdefault("rebalances", 0)
    px = panel.iloc[-1]

    due = st["last_rebalance"] is None
    if days_due is not None:
        due = days_due
    if due:
        w = weights_fn(panel, p)
        equity = _mark(st["cash"], st["positions"], px)
        rate = float(p["cost_bps"]) / 10_000.0
        for sym in panel.columns:
            price = px.get(sym)
            if price is None or price != price:
                continue
            price = float(price)
            held = float(st["positions"].get(sym, {}).get("qty", 0.0))
            delta = w.get(sym, 0.0) * equity - held * price
            if abs(delta) < max(1.0, equity * 0.002):
                continue
            if delta > 0:
                fee = delta * rate
                if delta + fee > st["cash"]:
                    delta = max(0.0, st["cash"] / (1.0 + rate))
                    fee = delta * rate
                if delta <= 0:
                    continue
                old_cost = st["positions"].get(sym, {}).get("cost", price)
                new_qty = held + delta / price
                st["positions"][sym] = {"qty": new_qty,
                                        "cost": (held * old_cost + delta) / new_qty}
                st["cash"] -= delta + fee
            else:
                sell = min(-delta, held * price)
                if sell <= 0:
                    continue
                new_qty = held - sell / price
                st["cash"] += sell * (1.0 - rate)
                if new_qty <= 1e-9:
                    st["positions"].pop(sym, None)
                else:
                    st["positions"][sym]["qty"] = new_qty
        st["last_rebalance"] = today
        st["rebalances"] = int(st.get("rebalances", 0)) + 1
        st["holdings"] = sorted(st["positions"])

    equity = _mark(st["cash"], st["positions"], px)
    L.parent.mkdir(parents=True, exist_ok=True)
    tmp = L.with_name(L.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(st, indent=2, sort_keys=True, default=str))
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, L)
    record_fn(Path(csv_path), today,
              {"date": today, "equity": round(equity, 2), "cash": round(st["cash"], 2),
               "positions": len(st["positions"]),
               "rebalances": int(st.get("rebalances", 0))})
    out = {"challenger": name, "would_hold": sorted(st["positions"]),
           "would_earn_equity": round(equity, 2), "rebalanced": bool(due)}
    if log is not None:
        log(f"SHADOW {name}: would hold {len(st['positions'])} "
            f"({', '.join(sorted(st['positions'])) or 'cash'}), "
            f"shadow equity ${equity:,.2f}, no orders placed")
    return out
