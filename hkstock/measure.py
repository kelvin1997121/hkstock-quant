"""Costs, fills and t values registered in research/PREREG_2027-01-02_cost_benchmark_t.md.

Parts 1 and 4 of that file, and the pieces the other two share:
  backtests()     the score and buy/sell-level backtests with real costs and next-open entries
  pick_record()   the daily five-session picks as one daily portfolio
  portfolio_t()   mean, t and interval of a daily series in which every session counts once
  start_now()     writes the day this way of measuring went live, once, to data/measure_start.json

The figures of the earlier method are produced by backtest.py, levels.py, tracking.py and plans.py as
before and stay beside these. The rules here are registered: do not change them without a new file.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import data, paper

NOTIONAL = {"hk": 20_000.0, "us": 2_500.0}      # per trade, in the stock's own currency
T_PASS, NW_LAGS = 2.0, 5
TOP, MIN_NAMES = 10, 20
PICK_HOLD = 5


def started(m: str) -> date | None:
    """First day of the new samples in this market, or None before the code has gone live."""
    d = paper.read_json(data.DATA / "measure_start.json", {}).get(m)
    return date.fromisoformat(d) if d else None


def start_now(m: str, today: date) -> date:
    """Write the first day down, once. Only the published plan update (plans.update) may call this."""
    path = data.DATA / "measure_start.json"
    d = paper.read_json(path, {})
    if m not in d:
        d[m] = today.isoformat()
        paper.write_json(path, d)
    return date.fromisoformat(d[m])


def side_cost(m: str, side: str, price, double: bool = False) -> float:
    """Fee plus slippage for one side of a trade of the registered size, as a share of its value."""
    v = NOTIONAL[m]
    c = paper.fee(m, side, v / float(price), v) / v + paper.SLIP[m]
    return c * 2 if double else c


def newey_west_se(x, lags: int = NW_LAGS) -> float | None:
    """Standard error of the mean allowing for correlation between nearby sessions."""
    x = np.asarray(x, float)
    n = len(x)
    if n < 3:
        return None
    e = x - x.mean()
    s = e @ e / n
    for k in range(1, min(lags, n - 1) + 1):
        s += 2 * (1 - k / (lags + 1)) * (e[k:] @ e[:-k]) / n
    return math.sqrt(s / n) if s > 0 else None


def portfolio_t(series) -> dict:
    """Every session counts once, so trades that overlap are never counted as separate evidence."""
    x = np.asarray(list(series), float)
    n = len(x)
    sd = x.std(ddof=1) if n >= 3 else 0.0
    se = newey_west_se(x)
    return {"sessions": n, "sum": float(x.sum()) if n else 0.0,
            "t": float(x.mean() / sd * math.sqrt(n)) if sd > 0 else None,
            "t_nw": float(x.mean() / se) if se else None}


def _r(v, nd: int = 2):
    return None if v is None or not np.isfinite(v) else round(float(v), nd)


def _mean_t(vals, overlap: float = 1.0):
    x = np.asarray(vals, float)
    if len(x) < 10:
        return (float(x.mean()) if len(x) else None), None
    sd = x.std(ddof=1)
    return float(x.mean()), float(x.mean() / sd * math.sqrt(len(x) / overlap)) if sd > 0 else None


# ---------------------------------------------------------------- part 1: backtests
def score_test(prices, score: pd.DataFrame, m: str, step: int, hold: int) -> dict:
    """Top ten by score, bought at the open after the signal and held `hold` sessions to that open.
    hold / step sleeves run side by side; each pays only for the names it changes."""
    cols = list(score.columns)
    seen = prices.valid_bars()[cols]
    opens = prices.open[cols].where(seen)
    s_all = score.where(seen)
    pos = {d: i for i, d in enumerate(prices.close.index)}
    sleeves = max(1, hold // step)
    held: dict[int, tuple[set, int]] = {}      # sleeve -> (names, row of the result that holds them)
    ics, gross, cost, used, missing = [], [], [], [], 0
    last_exit = {}
    for k, d in enumerate(score.index[::step]):
        i = pos[d]
        if i + 1 + hold >= len(prices.close):
            break
        s = s_all.iloc[i].dropna()
        if len(s) < MIN_NAMES:
            continue
        a, b = opens.iloc[i + 1][s.index], opens.iloc[i + 1 + hold][s.index]
        r = b / a - 1
        if not np.isfinite(r).all():
            missing += 1
            continue
        ic = s.rank().corr(r.rank())
        if not np.isfinite(ic):
            missing += 1
            continue
        picks = set(s.nlargest(TOP).index)
        old = held.get(k % sleeves, (set(), None))[0]
        c = sum(side_cost(m, "buy", a[t]) for t in picks - old)
        # a name leaves at today's open; without one, its price on the day it was last sold for the test
        c += sum(side_cost(m, "sell", a[t] if t in a and np.isfinite(a[t]) else last_exit[t]) for t in old - picks)
        last_exit.update({t: float(b[t]) for t in picks})
        held[k % sleeves] = (picks, len(cost))
        ics.append(ic)
        gross.append(float(r[list(picks)].mean() - r.mean()))
        cost.append(c / len(picks))
        used.append(d)
    for names, row in held.values():            # the last basket of each sleeve is sold at the end
        cost[row] += sum(side_cost(m, "sell", last_exit[t]) for t in names) / len(names)
    if not used:
        return {"n": 0, "missing_dates": missing, "pass": False}
    overlap = hold / step
    ic, t = _mean_t(ics, overlap)
    g, c = np.array(gross), np.array(cost)
    net, net_t = _mean_t(g - c, overlap)
    return {"n": len(used), "start": str(used[0].date()), "end": str(used[-1].date()), "missing_dates": missing,
            "ic": _r(ic, 3), "t": _r(t), "gross": _r(g.mean() * 100), "cost": _r(c.mean() * 100),
            "net": _r(net * 100), "net_t": _r(net_t), "net_double": _r((g - 2 * c).mean() * 100),
            "hit": _r((g - c > 0).mean() * 100, 1),
            "pass": bool(t is not None and t >= T_PASS and net > 0)}


def _level_trade(o, h, l, c, stop, target, risk, m, mult: float):
    """One trade in R: prices from the entry session on. mult scales fees and slippage (0, 1 or 2)."""
    slip, n = paper.SLIP[m] * mult, len(o)
    entry = o[0] * (1 + slip)
    why, px = "open", c[-1] * (1 - slip)
    for j in range(n):
        if l[j] <= stop:
            why, px = "stop", min(o[j], stop) * (1 - slip)
            break
        if h[j] >= target:
            why, px = "target", max(o[j], target)
            break
    sh = NOTIONAL[m] / entry
    fees = mult * (paper.fee(m, "buy", sh, sh * entry) + paper.fee(m, "sell", sh, sh * px)) / sh
    return why, (px - entry - fees) / risk


def level_test(prices, short: pd.DataFrame, L: dict, m: str, days: int = 10, step: int = 5) -> dict:
    """Top ten short picks with the system's stop and first target, bought at the next open."""
    seen = prices.valid_bars()
    c, h, lo, o = prices.close, prices.high, prices.low, prices.open
    pos = {d: i for i, d in enumerate(c.index)}
    rows, missing, skipped = [], 0, 0
    for d in short.index[::step]:
        i = pos[d]
        if i + days >= len(c):
            break
        s = short.loc[d].where(seen.loc[d, short.columns]).dropna()
        if len(s) < MIN_NAMES:
            continue
        day, gap, out = slice(i + 1, i + 1 + days), False, 0
        found = []
        for t in s.nlargest(TOP).index:
            stop, tg, ref = L["stop"][t].iloc[i], L["t1"][t].iloc[i], c[t].iloc[i]
            if not (np.isfinite(stop) and np.isfinite(tg) and stop < ref < tg):
                continue
            first = o[t].iloc[i + 1]
            if not seen[t].iloc[i + 1] or not np.isfinite(first):
                gap = True
                break
            if first <= stop or first >= tg:
                out += 1
                continue
            bars = [x[t].iloc[day].to_numpy(float) for x in (o, h, lo, c)]
            ok = seen[t].iloc[day].to_numpy(bool) & np.isfinite(np.array(bars)).all(axis=0)
            if not ok.all():                     # fine only if the trade was over before the gap
                k = int(np.argmin(ok))
                if not ((bars[2][:k] <= stop) | (bars[1][:k] >= tg)).any():
                    gap = True
                    break
                bars = [x[:k] for x in bars]
            found.append((d, *_level_trade(*bars, stop, tg, ref - stop, m, 1),
                          _level_trade(*bars, stop, tg, ref - stop, m, 0)[1],
                          _level_trade(*bars, stop, tg, ref - stop, m, 2)[1]))
        if gap:
            missing += 1                          # the whole date goes, never just the awkward stock
            continue
        skipped += out
        rows += found
    if len(rows) < 50:
        return {"n": len(rows), "missing_dates": missing, "skipped": skipped, "pass": False}
    df = pd.DataFrame(rows, columns=["d", "why", "net", "gross", "double"])
    day_net = df.groupby("d")["net"].mean()
    t = _mean_t(day_net, days / step)[1]
    share = lambda k: _r((df["why"] == k).mean() * 100, 1)
    return {"n": len(df), "dates": len(day_net), "start": str(df["d"].min().date()), "end": str(df["d"].max().date()),
            "missing_dates": missing, "skipped": skipped, "target_first": share("target"),
            "stop_first": share("stop"), "neither": share("open"), "mean_r": _r(df["net"].mean(), 3),
            "gross_r": _r(df["gross"].mean(), 3), "double_r": _r(df["double"].mean(), 3), "t": _r(t),
            "pass": bool(t is not None and t >= T_PASS and df["net"].mean() > 0)}


def backtests(prices, short: pd.DataFrame, long: pd.DataFrame, L: dict, m: str) -> dict | None:
    """The three backtests measured the registered way, or None when the feed has no opening prices."""
    if prices.open is None:
        return None
    return {"notional": NOTIONAL[m], "short": score_test(prices, short, m, 5, 5),
            "long": score_test(prices, long, m, 20, 60), "plan": level_test(prices, short, L, m)}


# ---------------------------------------------------------------- part 4: the daily pick records
# A receipt needs an actual publication time, not a date masquerading as midnight.
# The native writers use minute-precision HKT; allow ISO timestamps with seconds,
# fractional seconds and explicit UTC offsets as well.
_PUBLICATION_STAMP = re.compile(
    r"(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{8})[ T]"
    r"(?:[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:[.,][0-9]{1,6})?)?"
    r"|[0-9]{4}(?:[0-9]{2}(?:[.,][0-9]{1,6})?)?)"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3])(?::?[0-5][0-9])?)?"
)


def _published(stamp: object, m: str) -> tuple[datetime, date] | None:
    if not isinstance(stamp, str) or not _PUBLICATION_STAMP.fullmatch(stamp):
        return None
    try:
        t = datetime.fromisoformat(stamp)
        if t.tzinfo is None:
            t = t.replace(tzinfo=ZoneInfo("Asia/Hong_Kong"))
        # Keep the actual instant for the first-open comparison; only membership
        # in the prospective sample uses the exchange-local calendar day.
        return t, t.astimezone(paper.TZ[m]).date()
    except (ValueError, OverflowError):
        return None


def pick_record(prices, log: dict, key: str, index: str, m: str, start: date) -> dict:
    """Every call buys its frozen basket at the first open after it was published and sells at the
    close of the fifth session. Descriptive only. Stock returns include dividends, the index does not."""
    out = {"start": start.isoformat(), "calls": 0, "pending": 0, "missing": 0, "no_picks": 0,
           "invalid_logged": 0}
    if prices.open is None:
        return {**out, "unavailable": True}
    seen, opens, close = prices.valid_bars(), prices.open, prices.close
    idx = close.index
    open_at = [datetime(d.year, d.month, d.day, 9, 30, tzinfo=paper.TZ[m]) for d in idx]
    y, vs_index, vs_list = {}, {}, {}
    for _, e in sorted(log.items()):
        if e.get("logged") is None or not e.get("universe"):
            continue
        receipt = _published(e["logged"], m)
        if receipt is None:
            # Unknown calendar membership: report without guessing a day or
            # treating the entry as a zero-return call. Legacy missing receipts
            # retain their prior treatment above.
            out["invalid_logged"] += 1
            continue
        when, local_day = receipt
        if local_day < start:
            continue
        picks = list(dict.fromkeys(e.get(key) or []))
        if not picks:
            out["no_picks"] += 1
            continue
        i = next((k for k, o in enumerate(open_at) if o > when), None)
        if i is None or i + PICK_HOLD > len(idx):
            out["pending"] += 1
            continue
        names = list(dict.fromkeys(picks + list(e["universe"])))
        j = i + PICK_HOLD - 1
        rows = idx[i:j + 1]
        if (not set(names) <= set(close.columns) or not bool(seen.iloc[[i, j]][names].all().all())
                or not np.isfinite(opens.iloc[i][names + [index]].astype(float)).all()
                or not np.isfinite(close.iloc[i:j + 1][names + [index]].astype(float)).all().all()):
            out["missing"] += 1
            continue
        base = opens.iloc[i][names + [index]]
        level = close.iloc[i:j + 1][names + [index]] / base
        move = level.diff().fillna(level - 1)       # each session's result as a share of the money put in
        got = move[picks].mean(axis=1)
        got.iloc[0] -= float(np.mean([side_cost(m, "buy", base[t]) for t in picks]))
        got.iloc[-1] -= float(np.mean([side_cost(m, "sell", close[t].iloc[j]) * level[t].iloc[-1] for t in picks]))
        other = move[list(e["universe"])].mean(axis=1)
        for d in rows:
            y[d] = y.get(d, 0.0) + got[d]
            vs_index[d] = vs_index.get(d, 0.0) + got[d] - move[index][d]
            vs_list[d] = vs_list.get(d, 0.0) + got[d] - other[d]
        out["calls"] += 1
    if not out["calls"]:
        return out
    days = idx[(idx >= min(y)) & (idx <= max(y))]
    for name, x in (("net", y), ("vs_index", vs_index), ("vs_list", vs_list)):
        p = portfolio_t([x.get(d, 0.0) for d in days])
        out[name] = {"mean": _r(p["sum"] / out["calls"] * 100), "t": _r(p["t"]), "t_nw": _r(p["t_nw"])}
    out["sessions"] = len(days)
    return out


def pick_records(prices, index: str, m: str, suffix: str) -> dict | None:
    begin = started(m)
    if begin is None:
        return None
    load = lambda name: paper.read_json(data.DATA / name, {})
    return {"system": pick_record(prices, load(f"signals_log{suffix}.json"), "short", index, m, begin),
            "claude": pick_record(prices, load("claude_log.json").get(m, {}), "picks", index, m, begin)}
