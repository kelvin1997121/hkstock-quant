"""Live forward test: every after-close run logs the day's calls; later runs score them.

This is the only test that cannot be flattered by hindsight, because each call is
written down before its outcome exists (the git history of data/signals_log.json
shows when).
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .data import DATA
from . import market_days



def _log(suffix: str):
    return DATA / f"signals_log{suffix}.json"


def load(suffix: str = "") -> dict:
    p = _log(suffix)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def record(date: str, regime: dict, short: list[str], long: list[str], suffix: str = "",
           universe: list[str] | None = None, logged_at: str | None = None) -> None:
    log = load(suffix)
    LOG = _log(suffix)
    if date in log:
        return  # keep the first after-close call immutable, like the trade-plan record
    log[date] = {"regime_score": regime["score"], "label": regime["label"], "short": short, "long": long}
    if universe is not None:
        log[date]["universe"] = sorted(set(universe))
    if logged_at is not None:
        log[date]["logged"] = logged_at
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")


def _is_late(day: str, logged: str | None, market: str | None) -> bool:
    """A source-date forecast must exist before the next exchange session opens.

    Legacy system records lack timestamps; retain them, flag them separately below.
    """
    if logged is None or market is None:
        return False
    try:
        asof = date.fromisoformat(day)
        stamp = datetime.fromisoformat(logged)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=ZoneInfo("Asia/Hong_Kong"))
        tz = ZoneInfo("Asia/Hong_Kong" if market == "hk" else "America/New_York")
        nxt = asof + timedelta(days=1)
        while nxt.weekday() >= 5 or market_days.is_holiday(market, nxt):
            nxt += timedelta(days=1)
        return stamp.astimezone(tz).date() < asof or stamp >= datetime.combine(nxt, time(9, 30), tz)
    except (TypeError, ValueError):
        return True


def _basket(prices, observed, i, horizon, picks, universe):
    """Do not silently drop losing/unavailable constituents or reweight a frozen basket."""
    if not picks:
        return None, None, "no_picks"
    c = prices.close
    names = list(dict.fromkeys(universe))
    picks = list(dict.fromkeys(picks))
    all_names = list(dict.fromkeys(names + picks))
    if not names or not set(all_names).issubset(c.columns):
        return None, None, "missing"
    valid = observed.iloc[i][all_names] & observed.iloc[i + horizon][all_names]
    if not bool(valid.all()):
        return None, None, "missing"
    fwd = c.iloc[i + horizon][all_names] / c.iloc[i][all_names] - 1
    if not np.isfinite(fwd).all():
        return None, None, "missing"
    return float(fwd[picks].mean()), float(fwd[names].mean()), "scored"


def _mature(prices, i, horizon, index):
    c = prices.close[index]
    a, b = c.iloc[i], c.iloc[i + horizon]
    if not (np.isfinite(a) and np.isfinite(b) and a > 0 and b > 0):
        return None
    return float(b / a - 1)


def _universe(e, stock_cols, mask, i):
    """New calls freeze the point-in-time stock basket; legacy calls remain labelled as such."""
    return e.get("universe") if e.get("universe") is not None else [
        t for t in stock_cols if t in mask and bool(mask[t].iloc[i])]


def _scored(prices, log, stock_cols, index, market, horizon, picks_key):
    c = prices.close
    observed = prices.valid_bars()
    idx = {d.strftime("%Y-%m-%d"): i for i, d in enumerate(c.index)}
    counts = {"pending": 0, "late": 0, "invalid": 0, "legacy": 0, "missing_picks": 0, "no_picks": 0}
    rows = []
    for d, e in sorted(log.items()):
        if _is_late(d, e.get("logged"), market):
            counts["late"] += 1
            continue
        i = idx.get(d)
        if i is None:
            # A call published during an unfinished source session is not invalid;
            # its source bar and horizon have simply not matured yet.
            counts["pending" if not idx or d > max(idx) else "invalid"] += 1
            continue
        if i + horizon >= len(c):
            counts["pending"] += 1
            continue
        r = _mature(prices, i, horizon, index)
        if r is None:
            counts["invalid"] += 1
            continue
        if e.get("universe") is None or not e.get("logged"):
            counts["legacy"] += 1
        top, uni, status = _basket(prices, observed, i, horizon, e.get(picks_key, []),
                                   _universe(e, stock_cols, observed, i))
        if status == "missing":
            counts["missing_picks"] += 1
        elif status == "no_picks":
            counts["no_picks"] += 1
        rows.append((d, e, r, top, uni))
    return rows, counts


def evaluate(prices, stock_cols: list[str], index: str, suffix: str = "", horizon: int = 5,
             market: str | None = None) -> dict:
    resolved, counts = _scored(prices, load(suffix), stock_cols, index, market, horizon, "short")
    rows, ex, agree, series = [], [], [], []
    for d, e, r, top, uni in resolved:
        edge = (top - uni) * 100 if top is not None and uni is not None else None
        ok = bool(np.sign(e["regime_score"]) == np.sign(r))
        agree.append(ok)
        if edge is not None:
            ex.append(edge)
        rows.append({"date": d, "label": e["label"], "score": e["regime_score"],
                     "short_ret": round(top * 100, 2) if top is not None else None,
                     "universe_ret": round(uni * 100, 2) if uni is not None else None,
                     "index_ret": round(r * 100, 2)})
        series.append({"date": d, "excess": round(edge, 2) if edge is not None else None, "regime_ok": ok})
    return {**counts, "n": len(rows), "pick_n": len(ex), "horizon": horizon,
            "short_excess": round(float(np.mean(ex)), 2) if ex else None,
            "short_hit": round(float(np.mean(np.array(ex) > 0)) * 100, 1) if ex else None,
            "regime_hit": round(float(np.mean(agree)) * 100, 1) if agree else None,
            "rows": rows[-20:][::-1], "series": series[-120:]}


def evaluate_claude(prices, stock_cols: list[str], index: str, market: str, horizon: int = 5) -> dict:
    """Score the first timely call, with complete outcomes only for the frozen pick basket."""
    p = DATA / "claude_log.json"
    log = (json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}).get(market, {})
    resolved, counts = _scored(prices, log, stock_cols, index, market, horizon, "picks")
    hits, ex, series = [], [], []
    for d, e, r, top, uni in resolved:
        ok = {"偏升": r > 0, "偏跌": r < 0, "震盪": abs(r) < 0.01}.get(e["call"], False)
        hits.append(ok)
        edge = (top - uni) * 100 if top is not None and uni is not None else None
        if edge is not None:
            ex.append(edge)
        series.append({"date": d, "call": e["call"], "index_ret": round(r * 100, 2), "ok": bool(ok),
                       "excess": round(edge, 2) if edge is not None else None})
    return {**counts, "n": len(hits), "pick_n": len(ex),
            "call_hit": round(float(np.mean(hits)) * 100, 1) if hits else None,
            "pick_excess": round(float(np.mean(ex)), 2) if ex else None, "series": series[-120:]}
