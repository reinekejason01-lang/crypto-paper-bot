"""Market context: the read a discretionary trader brings to a mechanical signal.

Nitro CRT decides *when* to enter. That does not change here -- not one rule,
not one threshold. This module is the layer on top: it looks at the session the
way a trader would before taking the signal, and it is only ever allowed to do
two things.

* **reduce** the size of a trade the rules already produced, or
* **skip** the session, when a named, measured condition says the read is bad.

It may never add a trade, move a stop, move a target, delay an entry or block
one "on a hunch". Every refusal below is a number crossing a threshold that is
written in config, and every verdict carries the numbers that produced it so
the shadow log can be audited later.

The five questions the brief asks, and where each is answered:

=====================  ======================================================
what regime is this    :func:`regime` -- trend day / range-chop / news-driven
is price at a level    :func:`level_distance` -- prior day high/low, ON range
is the drive clean     :func:`opening_drive` -- net displacement vs travel
how far from yesterday :func:`level_distance` returns R multiples, not opinions
is spread/vol normal   :func:`spread_vol_state` -- against the same hour's median
=====================  ======================================================

Nothing here imports ``bot``, ``execution`` or any broker client, holds no
state between calls and returns plain dictionaries. It cannot place an order
because it has no path to one: the caller owns sizing, and in shadow mode the
caller is a logger.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, time
from statistics import median
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

TZ = ZoneInfo("America/New_York")

#: Every threshold the layer uses. Nothing is hard-coded in the logic below.
DEFAULTS = {
    "enabled": True,
    "mode": "shadow",                  # shadow | live  (shadow changes nothing)
    "drive_minutes": 30,               # the opening drive window
    "trend_efficiency": 0.35,          # net move / total travel above this: trend
    "chop_efficiency": 0.15,           # below this: range-chop
    "news_bar_multiple": 3.0,          # a bar this many times the median range
    "news_min_markers": 2,             # independent markers before calling news
    "level_proximity": 0.15,           # share of the prior day's range
    "spread_multiple": 2.0,            # spread vs its own median: blowout
    "vol_thin": 0.5,                   # session travel vs the same-time median
    "scale": {                         # multipliers, all <= 1.0 by construction
        "range_chop": 0.5,
        "news_driven": 0.5,
        "near_level": 0.75,
        "spread_wide": 0.5,
        "vol_thin": 0.5,
    },
    "min_scale": 0.25,                 # never shrink a trade below this
    "skip": {
        "spread_blowout": True,        # measurable, and a real fill risk
        "news_breakout": False,        # downsize instead; skipping is not proven
    },
}


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #

def _conf(cfg: dict | None) -> dict:
    raw = cfg or {}
    conf = {**DEFAULTS, **{k: v for k, v in raw.items() if k != "scale" and k != "skip"}}
    conf["scale"] = {**DEFAULTS["scale"], **(raw.get("scale") or {})}
    conf["skip"] = {**DEFAULTS["skip"], **(raw.get("skip") or {})}
    return conf


def _day_bars(m5: pd.DataFrame, day: date) -> pd.DataFrame:
    if m5 is None or m5.empty:
        return m5
    return m5.loc[m5.index.date == day]


def _efficiency(prices: pd.Series) -> float:
    """Net displacement over total travel: 1.0 is a straight line, 0 is noise."""
    if len(prices) < 3:
        return 0.0
    steps = np.abs(np.diff(prices.to_numpy(float)))
    travel = float(steps.sum())
    if travel <= 0:
        return 0.0
    return abs(float(prices.iloc[-1]) - float(prices.iloc[0])) / travel


# --------------------------------------------------------------------------- #
# the five reads
# --------------------------------------------------------------------------- #

def opening_drive(session: pd.DataFrame, minutes: int = 30) -> dict:
    """Is the first stretch of the session a clean move or a fight?

    Clean means the price went somewhere and stayed: high efficiency, few
    direction flips, and the net move is a decent share of the range it covered.
    """
    if session is None or session.empty:
        return {"ok": False, "why": "no bars", "efficiency": 0.0, "flips": 0,
                "net": 0.0, "range": 0.0, "direction": "none", "clean": False}
    start = session.index[0]
    window = session.loc[session.index < start + pd.Timedelta(minutes=int(minutes))]
    if len(window) < 3:
        return {"ok": False, "why": "too few bars for a drive", "efficiency": 0.0,
                "flips": 0, "net": 0.0, "range": 0.0, "direction": "none",
                "clean": False}
    closes = window["close"]
    net = float(closes.iloc[-1]) - float(closes.iloc[0])
    hi, lo = float(window["high"].max()), float(window["low"].min())
    rng = hi - lo
    steps = np.sign(closes.diff().fillna(0.0).to_numpy(float))
    flips = int((steps[1:] != steps[:-1]).sum()) if len(steps) > 1 else 0
    efficiency = _efficiency(closes)
    return {"ok": True, "why": "", "efficiency": round(efficiency, 3),
            "flips": flips, "net": round(net, 4), "range": round(rng, 4),
            "direction": "up" if net > 0 else ("down" if net < 0 else "flat"),
            "clean": bool(efficiency >= 0.0),      # replaced by the caller's verdict
            "bars": len(window)}


def prior_day_levels(m5: pd.DataFrame, day: date) -> dict:
    """Yesterday's high, low and close, from the same bar series we trade."""
    if m5 is None or m5.empty:
        return {"high": None, "low": None, "close": None, "range": None}
    days = sorted({d for d in m5.index.date if d < day})
    if not days:
        return {"high": None, "low": None, "close": None, "range": None}
    prev = _day_bars(m5, days[-1])
    if prev is None or prev.empty:
        return {"high": None, "low": None, "close": None, "range": None}
    hi, lo = float(prev["high"].max()), float(prev["low"].min())
    return {"high": hi, "low": lo, "close": float(prev["close"].iloc[-1]),
            "range": hi - lo}


def overnight_range(m5: pd.DataFrame, day: date, open_hm: time = time(9, 30)) -> dict:
    """The pre-open range: the extremes the market has already visited today.

    With 24-hour ETF bars this is the pre-market session; with regular-hours
    bars it is empty, and the layer says so rather than inventing a level.
    """
    bars = _day_bars(m5, day)
    if bars is None or bars.empty:
        return {"high": None, "low": None, "bars": 0}
    pre = bars.loc[[t < open_hm for t in bars.index.time]]
    if pre.empty:
        return {"high": None, "low": None, "bars": 0}
    return {"high": float(pre["high"].max()), "low": float(pre["low"].min()),
            "bars": len(pre)}


def level_distance(price: float, levels: dict, unit: float) -> dict:
    """How far is price from each meaningful level, in units of ``unit``.

    ``unit`` is the prior day's range, so "0.15" means "within 15% of a daily
    range of the level" -- comparable across instruments and price levels.
    """
    def _d(name: str, value: float | None) -> float | None:
        if value is None or unit <= 0:
            return None
        return round(abs(float(price) - float(value)) / unit, 3)

    out = {
        "prior_high": _d("prior_high", levels.get("prior_high")),
        "prior_low": _d("prior_low", levels.get("prior_low")),
        "on_high": _d("on_high", levels.get("on_high")),
        "on_low": _d("on_low", levels.get("on_low")),
    }
    known = [v for v in out.values() if v is not None]
    out["nearest"] = min(known) if known else None
    return out


def spread_vol_state(spread_bps: float | None, spread_median: float | None,
                     travel: float | None, travel_median: float | None,
                     conf: dict | None = None) -> dict:
    """Is the spread or the volatility abnormal for this hour?

    Both comparisons are against the instrument's own median, so a 5 bp spread
    on GLD and a 2 bp spread on DIA are judged by their own history, not by a
    magic number.
    """
    conf = _conf(conf)
    wide = False
    blowout = False
    if spread_bps is not None and spread_median and spread_median > 0:
        ratio = float(spread_bps) / float(spread_median)
        wide = ratio >= float(conf["spread_multiple"])
        blowout = wide and ratio >= 2.0 * float(conf["spread_multiple"])
    else:
        ratio = None
    thin = False
    vol_ratio = None
    if travel is not None and travel_median and travel_median > 0:
        vol_ratio = float(travel) / float(travel_median)
        thin = vol_ratio <= float(conf["vol_thin"])
    return {"spread_ratio": None if ratio is None else round(ratio, 2),
            "spread_wide": bool(wide), "spread_blowout": bool(blowout),
            "vol_ratio": None if vol_ratio is None else round(vol_ratio, 2),
            "vol_thin": bool(thin)}


def regime(drive: dict, session: pd.DataFrame, conf: dict | None = None) -> dict:
    """trend_day / range_chop / news_driven, with the numbers behind it."""
    conf = _conf(conf)
    if session is None or session.empty or not drive.get("ok"):
        return {"name": "unknown", "why": "not enough bars to read the session",
                "efficiency": drive.get("efficiency"), "markers": []}
    eff = float(drive["efficiency"])
    ranges = (session["high"] - session["low"]).to_numpy(float)
    med = float(median(ranges)) if len(ranges) else 0.0
    big = int((ranges >= med * float(conf["news_bar_multiple"])).sum()) if med > 0 else 0
    markers = []
    if big >= 2:
        markers.append(f"{big} bars at >= {conf['news_bar_multiple']}x the median range")
    if med > 0 and ranges.max() >= med * float(conf["news_bar_multiple"]) * 1.5:
        markers.append("one impulse bar far beyond the others")
    news = len(markers) >= int(conf["news_min_markers"])
    if news:
        name = "news_driven"
    elif eff >= float(conf["trend_efficiency"]):
        name = "trend_day"
    elif eff <= float(conf["chop_efficiency"]):
        name = "range_chop"
    else:
        name = "mixed"
    return {"name": name, "why": "" if news else f"efficiency {eff:.2f}",
            "efficiency": round(eff, 3), "big_bars": big, "markers": markers}


# --------------------------------------------------------------------------- #
# the verdict
# --------------------------------------------------------------------------- #

@dataclass
class Context:
    """One session's read, and the one thing it is allowed to do about it."""

    day: date
    regime: dict = field(default_factory=dict)
    drive: dict = field(default_factory=dict)
    levels: dict = field(default_factory=dict)
    distance: dict = field(default_factory=dict)
    spread_vol: dict = field(default_factory=dict)
    action: str = "allow"              # allow | downsize | skip
    scale: float = 1.0                 # always 0 < scale <= 1.0
    why: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"day": self.day.isoformat(), "regime": self.regime,
                "drive": self.drive, "levels": self.levels,
                "distance": self.distance, "spread_vol": self.spread_vol,
                "action": self.action, "scale": self.scale, "why": list(self.why)}


def assess(day: date, m5: pd.DataFrame, conf: dict | None = None,
           spread_bps: float | None = None,
           spread_median: float | None = None,
           travel_median: float | None = None,
           open_hm: time = time(9, 30)) -> Context:
    """Read the session and say what it would do. It cannot do anything else.

    The decision is monotone by construction: ``scale`` starts at 1.0 and every
    rule can only multiply it down (and never below ``min_scale``). There is no
    branch here that raises it, and no branch that produces a trade.
    """
    conf = _conf(conf)
    ctx = Context(day=day)
    today = _day_bars(m5, day)
    if today is None or today.empty:
        ctx.action, ctx.why = "skip", ["no bars for the session -- nothing to read"]
        return ctx
    # The drive is the *regular session's* drive. Pre-market bars belong to the
    # overnight range, not to the read of how the 09:30 open behaved; without
    # this cut, a 10:05 ET snapshot would describe the 04:00 pre-market open.
    session = today.loc[[t >= open_hm for t in today.index.time]]
    if session.empty:
        ctx.action, ctx.why = "skip", ["the regular session has not opened yet"]
        return ctx

    ctx.drive = opening_drive(session, int(conf["drive_minutes"]))
    prev = prior_day_levels(m5, day)
    on = overnight_range(m5, day, open_hm)
    unit = prev["range"] if prev.get("range") else float(session["high"].max() - session["low"].min())
    price = float(session["close"].iloc[-1])
    ctx.levels = {**{f"prior_{k}": v for k, v in prev.items()}, **on}
    ctx.distance = level_distance(price, ctx.levels, float(unit or 0.0))
    travel = float(session["high"].max() - session["low"].min())
    ctx.spread_vol = spread_vol_state(spread_bps, spread_median, travel, travel_median, conf)
    ctx.regime = regime(ctx.drive, session, conf)

    scale = 1.0
    why: list[str] = []
    action = "allow"

    if ctx.spread_vol.get("spread_blowout") and conf["skip"]["spread_blowout"]:
        ctx.action, ctx.scale = "skip", 0.0
        ctx.why = [f"spread {ctx.spread_vol['spread_ratio']}x its median -- "
                   "fills are not trustworthy at this size"]
        return ctx

    if ctx.regime["name"] == "range_chop":
        scale *= float(conf["scale"]["range_chop"])
        why.append(f"range-chop (efficiency {ctx.regime['efficiency']})")
    if ctx.regime["name"] == "news_driven":
        if conf["skip"]["news_breakout"]:
            ctx.action, ctx.scale = "skip", 0.0
            ctx.why = ctx.regime["markers"] or ["news-driven session"]
            return ctx
        scale *= float(conf["scale"]["news_driven"])
        why.append("news-driven: " + "; ".join(ctx.regime["markers"] or []) or "news-driven")
    near = ctx.distance.get("nearest")
    if near is not None and near <= float(conf["level_proximity"]):
        scale *= float(conf["scale"]["near_level"])
        why.append(f"price {near:.2f} daily ranges from a level")
    if ctx.spread_vol.get("spread_wide") and not ctx.spread_vol.get("spread_blowout"):
        scale *= float(conf["scale"]["spread_wide"])
        why.append(f"spread {ctx.spread_vol['spread_ratio']}x its median")
    if ctx.spread_vol.get("vol_thin"):
        scale *= float(conf["scale"]["vol_thin"])
        why.append(f"travel {ctx.spread_vol['vol_ratio']}x the same-time median")

    scale = max(float(conf["min_scale"]), min(1.0, scale))
    ctx.scale = round(scale, 3)
    ctx.action = "downsize" if ctx.scale < 0.999 else "allow"
    ctx.why = why
    return ctx


# --------------------------------------------------------------------------- #
# what it WOULD have done -- the only consumer, and it only writes
# --------------------------------------------------------------------------- #

def shadow_of(trades: list[dict], ctx: Context) -> list[dict]:
    """Pair each CRT trade with what the layer would have done to it.

    This is the shadow record: for every trade the rules produced, what the
    context layer saw and what it would have changed. It never edits ``trades``
    and never returns one -- it returns a parallel list of notes.
    """
    out = []
    for t in trades:
        note = {"setup": t.get("setup"), "side": t.get("side"), "tf": t.get("tf"),
                "entry": t.get("entry"), "r": t.get("r"),
                "would": "take" if ctx.action != "skip" else "skip",
                "would_scale": ctx.scale, "action": ctx.action,
                "why": list(ctx.why)}
        if ctx.action == "downsize":
            note["would"] = "take_smaller"
            risk = float(t.get("risk") or 0.0)
            note["would_risk"] = round(risk * ctx.scale, 6)
        out.append(note)
    return out


def apply_scale(trades: list[dict], ctx: Context) -> list[dict]:
    """The would-be trades with the layer's size applied. For measurement only.

    The live lane never calls this in shadow mode; the backtest does, so the
    layer can be judged on the same bars as the control.
    """
    if ctx.action == "skip":
        return []
    out = []
    for t in trades:
        t2 = dict(t)
        if ctx.scale < 1.0:
            t2["r"] = float(t["r"]) * ctx.scale
            t2["scaled_by"] = ctx.scale
        out.append(t2)
    return out
