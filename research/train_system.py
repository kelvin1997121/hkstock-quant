"""Runs research/PREREG_2026-12-28_training.md exactly. Do not change definitions here without a new
pre-registration.

  python -m research.test_short_strategies fetch    # Binance, S&P 500 and VIX prices, if not there yet
  python -m research.train_system fetch             # US stocks, 450 MB
  python -m research.train_system dev               # train and choose
  python -m research.train_system locked            # the one exam, chosen settings only

Needs numba, scikit-learn and lightgbm besides requirements.txt; nothing in the live system imports this file.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import zipfile
from itertools import combinations, product
from pathlib import Path

import numpy as np
import pandas as pd
from numba import njit, prange

from hkstock import indicators, levels, scoring
from hkstock.data import Prices
from research import test_short_strategies as earlier

CACHE = Path(__file__).parent / "cache"
OUT = Path(__file__).parent / "results_2026-12-28.json"
STOCKS = "https://github.com/SunsetWolf/qlib_dataset/releases/download/v2/qlib_data_us_1d_latest.zip"
MEMBERS = "https://raw.githubusercontent.com/fja05680/sp500/master/"
LISTS = ("archive/S%26P%20500%20Historical%20Components%20%26%20Changes.csv", "S%26P%20500%20Historical%20Components.csv")
PERIOD = {"stock": {"dev": ("2001-01-02", "2012-12-31"), "locked": ("2013-01-02", "2020-10-16")},
          "rank": {"dev": ("2004-01-05", "2012-12-31"), "locked": ("2013-01-03", "2020-10-16")},
          "coin": {"dev": ("2019-04-01", "2022-12-31"), "locked": ("2023-01-02", "2026-11-30")},
          "index": {"dev": ("1990-10-16", "2009-12-31"), "locked": ("2010-01-01", "2026-12-24")}}
FAULTS = {"CHK": None, "GNW": "2008-09-19", "JCI": "2007-07-02", "WY": "2010-07-20", "EXPE": "2011-12-21",
          "DHR": "2016-07-05", "ETN": "2019-08-15"}      # wrong prices in the set (None: the whole stock)
TAX = 0.005                                              # tax on the dividends of single stocks, a year
GATE, PASS = 2.0, 2.5                                    # t needed to sit the exam, and to pass it
NAMES = {"A": "點樣買賣候選股", "B": "學習排名揀美股", "C": "恐慌時加注標普", "D": "自動搜尋美股規則", "E": "自動搜尋加密貨幣規則"}


# ---------------------------------------------------------------- data
def fetch() -> None:
    import requests
    csv.field_size_limit(10 ** 8)

    def get(url: str) -> bytes:
        r = requests.get(url, timeout=900)
        r.raise_for_status()
        return r.content

    z = zipfile.ZipFile(io.BytesIO(get(STOCKS)))
    days = z.read("calendars/day.txt").decode().split()
    known = {line.split("\t")[0] for line in z.read("instruments/all.txt").decode().splitlines()}
    old, new = ([(r["date"], r["tickers"].split(",")) for r in csv.DictReader(io.StringIO(get(MEMBERS + u).decode()))] for u in LISTS)
    rows = old + [r for r in new if r[0] > old[-1][0]]   # companies under their later ticker for as long as that list runs
    rows = [(d, {x.strip().replace(".", "-") for x in t if not re.search(r"-\d{6}$", x)}) for d, t in rows]
    names = sorted({x for d, t in rows if "1999-06" <= d <= days[-1] for x in t if x in known})
    member, j = np.zeros((len(days), len(names)), bool), 0
    for i, d in enumerate(days):
        while j + 1 < len(rows) and rows[j + 1][0] <= d:
            j += 1
        member[i] = [n in rows[j][1] for n in names]

    def series(name: str, field: str) -> np.ndarray:     # little-endian floats, the first one is the day it starts on
        b, a = np.frombuffer(z.read(f"features/{name.lower()}/{field}.day.bin"), "<f4"), np.full(len(days), np.nan)
        a[int(b[0]):int(b[0]) + len(b) - 1] = b[1:]
        return a
    table = {f: np.column_stack([series(n, f) for n in names]) for f in ("open", "high", "low", "close", "volume")}
    index = np.column_stack([series("^gspc", f) for f in ("open", "close")])
    CACHE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(CACHE / "us.npz", days=np.array(days), names=np.array(names), member=member, index=index, **table)
    print(len(days), "days", len(names), "stocks", int(member[-1].sum()), "members on the last day")


def stocks() -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    """Day by stock tables; which stocks one could pick that day (in the S&P 500, a year of prices, traded, no wrong
    price in the year before or the three weeks after); the index's open and close."""
    z = np.load(CACHE / "us.npz")
    days, names = pd.to_datetime(z["days"]), z["names"]
    p = {k: pd.DataFrame(z[k], days, names) for k in ("open", "high", "low", "close", "volume")}
    can = pd.DataFrame(z["member"], days, names) & (p["close"].notna().rolling(250).sum() == 250) & (p["volume"] > 0)
    for n, d in FAULTS.items():
        if n in can:
            i = 0 if d is None else days.get_loc(d)
            can.iloc[max(i - 15, 0):len(days) if d is None else i + 251, can.columns.get_loc(n)] = False
    return p, can, pd.DataFrame(z["index"], days, ["open", "close"])


def market() -> pd.DataFrame:
    """S&P 500: price, value with dividends after tax, and the VIX."""
    spx, vix = pd.read_pickle(CACHE / "spx.pkl"), pd.read_pickle(CACHE / "vix.pkl")
    return pd.DataFrame({"price": spx, "fund": (1 + spx.pct_change().fillna(0) + earlier.DIVIDEND / 252).cumprod(),
                         "vix": vix.reindex(spx.index).ffill()})


def coins() -> dict[str, pd.DataFrame]:
    return earlier.coin_tables(pd.read_pickle(CACHE / "coins.pkl"))


# ---------------------------------------------------------------- numbers
def t_of(x: np.ndarray, overlap: int) -> float:
    """t of the average of daily values that each look `overlap` days ahead (Newey and West, over four times as many
    days, as with fewer their weights would miss part of the overlap)."""
    e, lags = x - x.mean(), 4 * overlap
    v = e @ e / len(x) + 2 * sum((1 - k / (lags + 1)) * (e[k:] @ e[:-k]) / len(x) for k in range(1, lags + 1))
    return float(x.mean() / np.sqrt(v / len(x))) if v > 0 else 0.0


def alpha(y: np.ndarray, markets: list[np.ndarray], lags: int = 4) -> tuple[float, float]:
    """The constant in a regression of weekly returns on the markets' weekly returns, and its t: the plain one or that of
    Newey and West, whichever is closer to zero."""
    x = np.column_stack([np.ones(len(y)), *markets])
    inv = np.linalg.inv(x.T @ x)
    b = inv @ x.T @ y
    e = y - x @ b
    u = x * e[:, None]
    s = u.T @ u
    for k in range(1, lags + 1):
        g = u[k:].T @ u[:-k]
        s = s + (1 - k / (lags + 1)) * (g + g.T)
    v = max((inv @ s @ inv)[0, 0], e @ e / (len(y) - x.shape[1]) * inv[0, 0])
    return float(b[0]), float(b[0] / np.sqrt(v)) if v > 0 else 0.0


def smooth(t: np.ndarray, near: np.ndarray | None = None) -> np.ndarray:
    """Half a setting's own t, half the average t of its neighbours, the settings that differ from it in one part only:
    a good setting among bad neighbours is luck. `near` holds the weights of the neighbours along the first part."""
    parts = [(t.sum(k, keepdims=True) - t) / (t.shape[k] - 1) for k in range(t.ndim)]
    if near is not None:
        parts[0] = np.tensordot(near, t, (1, 0))
    return 0.5 * t + 0.5 * np.mean(parts, axis=0)


def verdict(line: np.ndarray, others: dict[str, np.ndarray], markets: list[str], step: int, years: float) -> dict:
    """Skill: the constant of the pot's weekly returns on those of its markets. Money: ahead of everything the pot is
    set against. Every line starts at 1."""
    week = lambda v: v[::step][1:] / v[::step][:-1] - 1
    year = lambda v: round(float(100 * v[-1] ** (1 / years) - 100), 1)
    a, t = alpha(week(line), [week(others[m]) for m in markets])
    return {"year": year(line), "worst": round(float(100 * (line / np.maximum.accumulate(line) - 1).min()), 1), "t": round(t, 2),
            "skill": round(float(100 * a * len(week(line)) / years), 1), "beat": {k: year(v) for k, v in others.items()},
            "money": bool(all(line[-1] > v[-1] for v in others.values()))}


# ---------------------------------------------------------------- A: how a candidate is bought and sold
ENTRY = [("open", 0.0), ("system", 0.0), ("limit", 0.0), ("limit", 0.5), ("limit", 1.0)]
STOP = [("none", 0.0), ("system", 0.0), ("fixed", 1.5), ("fixed", 2.0), ("fixed", 3.0), ("fixed", 4.0), ("fixed", 6.0),
        ("trail", 3.0), ("trail", 4.0), ("trail", 6.0)]
GOAL = [("none", 0.0), ("system", 0.0), ("fixed", 1.5), ("fixed", 2.0), ("fixed", 3.0), ("fixed", 4.0), ("fixed", 6.0)]
KIND = {"none": 0, "open": 0, "system": 1, "limit": 2, "fixed": 2, "trail": 3}
NOW = (1, 1, 1)                                          # what the system does today
VALID, HOLD, FIRST = 3, 10, 10                           # sessions an order works; sessions held at most; candidates a day
FEE, SLIP = 0.001, 0.0005                                # one side: fee, and slippage of an order at market


@njit(parallel=True, cache=True)
def follow(o, h, l, c, io, ic, day, col, eh, st, t1, atr, ref, ek, em, sk, sm, gk, gm, fee, slip):
    """Every candidate under one way of trading: net return, the index's return meanwhile, days held (0: never bought) and
    days the money was set aside. Daily bars, the worse order inside a day: stop before target, no target on the day an
    order filled below the open. The index runs from the first open after the signal to the close of the day it was over,
    bought or not: counted from the day an order fills, it would start on days picked for having fallen."""
    n = len(day)
    net, idx, held, busy = np.zeros(n), np.zeros(n), np.zeros(n, np.int64), np.zeros(n, np.int64)
    for q in prange(n):
        k, a = col[q], atr[q]
        lim = np.inf if ek == 0 else (eh[q] if ek == 1 else ref[q] - em * a)
        j, seen, at, entry, first, end = day[q] + 1, 0, -1, 0.0, False, day[q] + 1
        while j < o.shape[0] and seen < VALID:
            if np.isfinite(o[j, k]) and np.isfinite(c[j, k]):
                seen += 1
                end = j
                if sk == 1 and o[j, k] <= st[q]:
                    break
                if ek == 0:
                    at, entry, first = j, o[j, k] * (1 + slip), True
                    break
                if o[j, k] <= lim:
                    at, entry, first = j, o[j, k], True
                    break
                if l[j, k] < lim:
                    at, entry = j, lim
                    break
            j += 1
        if at < 0:
            busy[q], idx[q] = end - day[q], ic[end] / io[day[q] + 1] - 1
            continue
        stop = -np.inf if sk == 0 else (st[q] if sk == 1 else entry - sm * a)
        goal = np.inf if gk == 0 else (t1[q] if gk == 1 else entry + gm * a)
        if goal <= entry:
            goal = np.inf
        top, count, out, last = entry, 0, 0.0, entry
        j = at
        while j < o.shape[0] and count < HOLD:
            if np.isfinite(o[j, k]) and np.isfinite(c[j, k]):
                count += 1
                end = j
                if l[j, k] <= stop:
                    out = min(o[j, k], stop) * (1 - slip)
                    break
                if j > at or first:
                    if o[j, k] >= goal:
                        out = o[j, k]
                        break
                    if h[j, k] > goal:
                        out = goal
                        break
                last = c[j, k]
                if sk == 3 and last > top:
                    top = last
                    stop = top - sm * a
            j += 1
        if out == 0.0:
            out = last * (1 - slip)
        held[q], busy[q] = end - at + 1, end - day[q]
        net[q] = out / entry * (1 - fee) - 1 - fee
        idx[q] = ic[end] / io[day[q] + 1] - 1
    return net, idx, held, busy


def candidates(p: dict, can: pd.DataFrame) -> dict[str, np.ndarray]:
    """The ten best short scores of every day, ranked as the live system does it (without the heat of the themes, which
    has no history), with the system's own levels."""
    prices = Prices(p["close"], p["high"], p["low"], p["volume"])
    f = indicators.features(prices)
    lv = levels.frames(prices, f)
    score = scoring.short_score({k: v.where(can) for k, v in f.items()}, list(can.columns))
    s = score.where(can & lv["stop"].notna() & lv["t1"].notna()).to_numpy()
    order = np.argsort(np.where(np.isfinite(s), -s, np.inf), axis=1, kind="stable")[:, :FIRST]
    day = np.flatnonzero(np.isfinite(s).sum(1) >= 50)
    row, col = np.repeat(day, FIRST), order[day].ravel()
    at = lambda frame: frame.to_numpy()[row, col]
    return {"day": row, "col": col, "eh": at(lv["entry_high"]), "st": at(lv["stop"]), "t1": at(lv["t1"]), "atr": at(lv["atr"]),
            "ref": at(p["close"])}


def trade(p: dict, index: pd.DataFrame, k: dict, ways, span: tuple[str, str], fee: float = FEE, slip: float = SLIP) -> dict:
    """{way: (net return, the index meanwhile, days held), one row a signal day, one column a candidate}. An order that
    never fills counts as nothing. Signals too close to the end of the period to be followed are left out."""
    days = p["close"].index
    o, h, l, c = (p[x].to_numpy(np.float64) for x in ("open", "high", "low", "close"))
    a, z = days.searchsorted(pd.Timestamp(span[0])), days.searchsorted(pd.Timestamp(span[1]), "right") - 1
    use = (k["day"] >= a) & (k["day"] <= z - VALID - HOLD)
    args = [k[x][use] for x in ("day", "col", "eh", "st", "t1", "atr", "ref")]
    out = {}
    for w in ways:
        (e, em), (s, sm), (g, gm) = ENTRY[w[0]], STOP[w[1]], GOAL[w[2]]
        net, idx, held, busy = follow(o, h, l, c, index["open"].to_numpy(np.float64), index["close"].to_numpy(np.float64), *args,
                                      KIND[e], em, KIND[s], sm, KIND[g], gm, fee, slip)
        out[w] = tuple(x.reshape(-1, FIRST) for x in (net - held * TAX / 252, idx + busy * earlier.DIVIDEND / 252, held))
    return out


def way_name(w) -> str:
    text = lambda x, none: none if x[0] in ("none", "open") else (x[0] if x[0] == "system" else f"{x[0]} {x[1]:g} ATR")
    return f"buy: {text(ENTRY[w[0]], 'next open')} | stop: {text(STOP[w[1]], 'none')} | target: {text(GOAL[w[2]], 'none')}"


def judge_way(got: dict, w: tuple, free: dict) -> dict:
    """A signal day counts once: the average of its ten candidates. `free` is the same without costs: a way that trades
    less often also saves costs, which is no skill."""
    reach = VALID + HOLD
    ahead, gross = ({x: (g[x][0] - g[x][1]).mean(1) for x in (w, NOW)} for g in (got, free))
    net, idx, held = got[w]
    bought = held > 0
    return {"way": way_name(w), "bought": round(100 * float(bought.mean()), 1), "days_held": round(float(held[bought].mean()), 1),
            "net_a_trade": round(100 * float(net[bought].mean()), 3), "net_an_order": round(100 * float(net.mean()), 3),
            "index_an_order": round(100 * float(idx.mean()), 3),
            "won": round(100 * float((net[bought] > 0).mean()), 1), "worst_5_percent": round(100 * float(np.quantile(net[bought], 0.05)), 1),
            "ahead_of_index_t": round(t_of(ahead[w], reach), 2), "net_t": round(t_of(net.mean(1), reach), 2),
            "better_than_now": round(100 * float((ahead[w] - ahead[NOW]).mean()), 3),
            "better_t": round(t_of(ahead[w] - ahead[NOW], reach), 2) if w != NOW else None,
            "better_before_costs": round(100 * float((gross[w] - gross[NOW]).mean()), 3),
            "better_before_costs_t": round(t_of(gross[w] - gross[NOW], reach), 2) if w != NOW else None, "signal_days": len(net)}


def family_a(phase: str, chosen=None) -> dict:
    p, can, index = stocks()
    k = candidates(p, can)
    if phase == "locked":
        w = tuple(chosen)
        got, free = (trade(p, index, k, (w, NOW), PERIOD["stock"]["locked"], *c) for c in ((FEE, SLIP), (0.0, 0.0)))
        r = judge_way(got, w, free)
        better = min(r["better_t"], r["better_before_costs_t"]) >= PASS
        return {"result": r, "now": judge_way(got, NOW, free), "better": better,
                "pass": better and r["ahead_of_index_t"] >= PASS and r["net_a_trade"] > 0}
    ways = list(product(range(len(ENTRY)), range(len(STOP)), range(len(GOAL))))
    got = trade(p, index, k, ways, PERIOD["stock"]["dev"])
    t = np.array([t_of((got[w][0] - got[w][1]).mean(1), VALID + HOLD) for w in ways]).reshape(len(ENTRY), len(STOP), len(GOAL))
    s = smooth(t)
    best = [tuple(int(v) for v in w) for w in np.dstack(np.unravel_index(np.argsort(-s, axis=None), s.shape))[0]]
    w = best[0]
    free = trade(p, index, k, (w, NOW), PERIOD["stock"]["dev"], 0.0, 0.0)
    r = judge_way(got, w, free)
    return {"tried": len(ways), "chosen": w, "result": r, "now": judge_way(got, NOW, free), "sits": w != NOW and min(r["better_t"], r["better_before_costs_t"]) >= GATE,
            "next_best": [f"{way_name(x)} | t {t[x]:.2f}, with neighbours {s[x]:.2f}" for x in best[1:6]]}


# ---------------------------------------------------------------- pots: shared by B, D and E
@njit(parallel=True, cache=True)
def leaders(score, can, grow, m):
    """For every day the m best scores of the day before, among the stocks one could pick then and that open today; -1
    where there are fewer. Row i of `score` and `can` is the day before row i of `grow`."""
    out = np.full((len(grow), m), -1, np.int64)
    for i in prange(len(grow)):
        best = np.full(m, -np.inf)
        for k in range(grow.shape[1]):
            v = score[i, k]
            if can[i, k] and v > best[m - 1] and np.isfinite(grow[i, k]):
                j = m - 1
                while j > 0 and v > best[j - 1]:
                    best[j], out[i, j] = best[j - 1], out[i, j - 1]
                    j -= 1
                best[j], out[i, j] = v, k
    return out


@njit(cache=True)
def pot(picks, grow, on, n, hold, cost):
    """Value over time of 1 split over `hold` pots that start one day after the other: each is set to its first n picks,
    1/n in each, every `hold` days, or to cash when `on` is off. The value is the average over all days one could have
    started on. Also how much was bought and sold, in pots. A stock without a price any more is sold at its last one."""
    days = len(grow)
    total, traded = np.zeros(days + 1), 0.0
    total[0] = 1.0
    for s in range(hold):
        cash = 1.0
        held, worth = np.full(n, -1), np.zeros(n)
        for i in range(days):
            if i % hold == s:
                value = cash + worth.sum()
                each, move = value / n, 0.0
                for q in range(n):
                    if held[q] >= 0:
                        want = 0.0
                        for j in range(n):
                            if on[i] and picks[i, j] == held[q]:
                                want = each
                        move += abs(want - worth[q])
                for j in range(n):
                    if on[i] and picks[i, j] >= 0:
                        new = each
                        for q in range(n):
                            if held[q] == picks[i, j]:
                                new = 0.0
                        move += new
                traded += move / value / hold
                cash = value - move * cost
                each = cash / n
                for j in range(n):
                    held[j] = picks[i, j] if on[i] else -1
                    worth[j] = each if held[j] >= 0 else 0.0
                cash -= worth.sum()
            for q in range(n):
                if held[q] >= 0:
                    g = grow[i, held[q]]
                    if np.isfinite(g):
                        worth[q] *= g
                    else:
                        cash += worth[q] * (1 - cost)
                        held[q], worth[q] = -1, 0.0
            total[i + 1] += (cash + worth.sum()) / hold
    return total, traded


@njit(cache=True)
def average(can, grow, hold):
    """All stocks one could pick in equal parts, set again every `hold` days, over all days one could have started on; no
    costs."""
    days, m = grow.shape
    total = np.zeros(days + 1)
    total[0] = 1.0
    for s in range(hold):
        cash, worth = 1.0, np.zeros(m)
        for i in range(days):
            if i % hold == s:
                value, count = cash + worth.sum(), 0
                for k in range(m):
                    count += can[i, k] and np.isfinite(grow[i, k])
                if count:
                    cash = 0.0
                    for k in range(m):
                        worth[k] = value / count if can[i, k] and np.isfinite(grow[i, k]) else 0.0
            for k in range(m):
                if worth[k] > 0:
                    if np.isfinite(grow[i, k]):
                        worth[k] *= grow[i, k]
                    else:
                        cash += worth[k]
                        worth[k] = 0.0
            total[i + 1] += (cash + worth.sum()) / hold
    return total


STEP = {"coin": 7, "stock": 5}                           # days in a week
MARKETS = {"coin": ["Bitcoin", "all coins"], "stock": ["S&P 500", "all stocks"]}


def cost(kind: str, n: int) -> float:
    """One side. A pot of HK$34,000: US$1 minimum a trade and 0.05% slippage for stocks; Binance's 0.1% and 0.1% for coins."""
    return 0.002 if kind == "coin" else 0.0005 + n / 4350


class Book:
    """Everything a pot needs, by day: what is known the evening before (rows a - 1 to z - 1) and what follows from one
    open to the next (rows a to z)."""

    def __init__(self, kind: str, span: tuple[str, str]):
        self.kind, m = kind, market()
        if kind == "coin":
            t = coins()
            names = [c for c in t["close"] if c not in ("BTC", "ETH")]
            o, c, usd = (t[k][names] for k in ("open", "close", "usd"))
            lead = t["close"]["BTC"]
            old = c.notna().rolling(earlier.HISTORY).sum() == earlier.HISTORY
            place = usd.rolling(30).median().where(old).rank(axis=1, ascending=False, method="first")
            self.can, self.p = place <= 50, None
        else:
            p, self.can, self.index = stocks()
            self.p, o, c, usd = p, p["open"], p["close"], p["close"] * p["volume"]
            lead = m["price"].reindex(c.index).ffill()
        self.open, self.close, self.usd, self.lead, self.days = o, c, usd, lead, c.index
        self.vix = m["vix"].reindex(c.index).ffill()
        self.a, self.z = c.index.searchsorted(pd.Timestamp(span[0])), c.index.searchsorted(pd.Timestamp(span[1]), "right") - 1
        self.before, self.now = slice(self.a - 1, self.z), slice(self.a, self.z + 1)
        grow = (o.shift(-1) / o).fillna(c / o)           # the last day of a stock: from its open to its close
        self.grow = (grow - (TAX / 252 if kind == "stock" else 0)).to_numpy()[self.now]
        self.years = (self.days[self.z] - self.days[self.a]).days / 365.25
        path = lambda g: np.cumprod(np.append(1.0, g))
        fund = m["fund"].reindex(c.index.union(m.index)).ffill().reindex(c.index).pct_change().to_numpy()[self.now]
        self.others = {"S&P 500": path(1 + fund), "all coins" if kind == "coin" else "all stocks":
                       average(self.can.to_numpy()[self.before], self.grow, STEP[kind])}
        if kind == "coin":
            g = (t["open"]["BTC"].shift(-1) / t["open"]["BTC"]).fillna(t["close"]["BTC"] / t["open"]["BTC"])
            self.others["Bitcoin"] = path(g.to_numpy()[self.now])

    def judge(self, picks: np.ndarray, on: np.ndarray, n: int, hold: int) -> dict:
        run = lambda times: pot(picks, self.grow, on, n, hold, cost(self.kind, n) * times)
        line, traded = run(1)
        r = verdict(line, self.others, MARKETS[self.kind], STEP[self.kind], self.years)
        flat = run(0)[0]
        double = run(2)[0]
        year = lambda v: round(float(100 * v[-1] ** (1 / self.years) - 100), 1)
        return r | {"no_cost": year(flat), "double_cost": year(double), "traded_a_year": round(float(traded / self.years), 1)}


# ---------------------------------------------------------------- B: a ranking learned from the past
LEARNERS = list(product(("lines", "trees"), (0, 1), (5, 10, 20), (5, 10)))     # model, setting, days ahead and held, stocks


def traits(b: Book) -> tuple[np.ndarray, list[str], np.ndarray]:
    """What the learner may see, all known at the close: each trait as a rank among that day's stocks (-0.5 to 0.5), and
    the state of the market."""
    p, can = b.p, b.can
    f = indicators.features(Prices(p["close"], p["high"], p["low"], p["volume"]))
    o, h, l, c, usd = p["open"], p["high"], p["low"], p["close"], b.usd
    r = c.pct_change(fill_method=None)
    mean, sd = (lambda x, n: x.rolling(n, min_periods=n).mean()), (lambda x, n: x.rolling(n, min_periods=n).std())
    day, night, ret = c / o - 1, o / c.shift() - 1, lambda n: c / c.shift(n) - 1
    m = b.lead.pct_change()
    beta = r.rolling(120).cov(m).div(m.rolling(120).var(), axis=0)
    x = {"ret1": r, "ret3": ret(3), "ret5": f["ret5"], "ret10": ret(10), "ret20": f["ret20"], "ret60": f["ret60"], "ret120": ret(120),
         "mom_12_1": f["mom_12_1"], "ma5": c / mean(c, 5) - 1, "ma20": f["dist_ma20"], "ma50": c / f["ma50"] - 1, "ma200": c / f["ma200"] - 1,
         "high250": f["drawdown"], "low250": c / c.rolling(250, min_periods=120).min() - 1, "rsi2": indicators.rsi(c, 2), "rsi14": f["rsi14"],
         "vol20": sd(r, 20), "vol60": f["vol60"], "vol_change": sd(r, 5) / f["vol60"], "best20": r.rolling(20).max(), "worst20": r.rolling(20).min(),
         "turn_ratio": f["turn_ratio"], "turn_long": mean(usd, 20) / mean(usd, 120), "size": mean(usd, 60), "cmf5": f["cmf5"], "cmf20": f["cmf20"],
         "night20": night.rolling(20).sum(), "day20": day.rolling(20).sum(), "night1": night, "place": (c - l) / (h - l), "atr": f["atr_pct"],
         "beta": beta, "own5": f["ret5"].sub(beta.mul(b.lead.pct_change(5), axis=0))}
    ranks = np.stack([(d.where(can).rank(axis=1, pct=True) - 0.5).fillna(0.0).to_numpy(np.float32) for d in x.values()], axis=2)
    low = lambda s: s.rolling(250, min_periods=60).rank(pct=True) - 0.5
    state = np.column_stack([low(b.vix), (b.lead > b.lead.rolling(200).mean()) - 0.5, (b.lead.pct_change(20) / 0.1).clip(-1, 1),
                             low(f["ret20"].where(can).std(axis=1))])
    return ranks, list(x), np.nan_to_num(state).astype(np.float32)


def ahead(b: Book, horizon: int) -> pd.DataFrame:
    """Return from the next open to the open `horizon` days later."""
    return b.open.shift(-1 - horizon) / b.open.shift(-1) - 1


def learn(kind: str, setting: int, horizon: int, x: np.ndarray, state: np.ndarray, y: np.ndarray, can: np.ndarray, years: np.ndarray,
          todo) -> np.ndarray:
    """A score for every day of each year in `todo`, from a model that has seen earlier years only. lines: a straight-line
    model (setting 1 adds every trait times the VIX rank); trees: boosted trees that also see the state of the market."""
    score = np.full(can.shape, np.nan)

    def table(i, k):
        a = x[i, k]
        if kind == "trees":
            return np.column_stack([a, state[i]])
        return np.column_stack([a, a * state[i, :1]]) if setting else a
    for year in todo:
        past = np.flatnonzero(years < year)[250:-(horizon + 1)][::5]      # a year to fill the traits; no target reaches into `year`
        i, k = np.nonzero(can[past] & np.isfinite(y[past]))
        i = past[i]
        if kind == "lines":
            from sklearn.linear_model import Ridge
            model = Ridge(alpha=0.01 * len(i))
        else:
            from lightgbm import LGBMRegressor
            model = LGBMRegressor(n_estimators=(200, 400)[setting], num_leaves=(31, 7)[setting], learning_rate=0.03, min_child_samples=1000,
                                  colsample_bytree=0.5, subsample=0.5, subsample_freq=1, reg_lambda=10, max_bin=63, random_state=0, verbose=-1)
        model.fit(table(i, k), y[i, k])
        i, k = np.nonzero(can & (years == year)[:, None])
        score[i, k] = model.predict(table(i, k))
    return score


def quality(b: Book, score: np.ndarray, horizon: int) -> tuple[float, float]:
    """Average rank correlation between the score and the return that followed, and its t."""
    s = pd.DataFrame(score[b.before])
    r = pd.DataFrame(ahead(b, horizon).to_numpy()[b.before]).where(s.notna())
    ic = s.where(r.notna()).rank(axis=1).corrwith(r.rank(axis=1), axis=1).dropna().to_numpy()
    return round(float(ic.mean()), 4), round(t_of(ic, horizon), 2)


def family_b(phase: str, chosen=None) -> dict:
    b = Book("stock", PERIOD["rank"][phase])
    x, _, state = traits(b)
    can, years, always = b.can.to_numpy(), b.days.year.to_numpy(), np.ones(b.z - b.a + 1, bool)
    todo = range(int(PERIOD["rank"][phase][0][:4]), int(PERIOD["rank"][phase][1][:4]) + 1)
    score = {}
    for which in dict.fromkeys(w[:3] for w in ([tuple(chosen)] if phase == "locked" else LEARNERS)):
        y = (ahead(b, which[2]).where(b.can).rank(axis=1, pct=True) - 0.5).to_numpy(np.float32)
        score[which] = learn(*which, x, state, y, can, years, todo)
    picks = {w: leaders(s[b.before], can[b.before], b.grow, 10) for w, s in score.items()}
    judged = lambda w: b.judge(picks[w[:3]], always, w[3], w[2]) | dict(zip(("ic", "ic_t"), quality(b, score[w[:3]], w[2])))
    now = {"now": today(b)}
    if phase == "locked":
        r = judged(tuple(chosen))
        return {"result": r, "pass": bool(r["t"] >= PASS and r["money"])} | now
    r = {w: judged(w) for w in LEARNERS}
    t = np.array([r[w]["t"] for w in LEARNERS]).reshape(2, 2, 3, 2)
    s = smooth(t).ravel()
    s[[not r[w]["money"] for w in LEARNERS]] -= 100       # those that made less than the markets come last
    best = LEARNERS[int(np.argmax(s))]
    return {"tried": len(LEARNERS), "chosen": best, "result": r[best], "sits": bool(r[best]["t"] >= GATE and r[best]["money"]),
            "all": {" ".join(map(str, w)): [r[w]["t"], r[w]["year"], r[w]["no_cost"], r[w]["ic"], r[w]["ic_t"]] for w in LEARNERS}} | now


def today(b: Book) -> dict:
    """The live system's two scores as they are, on the same stocks: reported, not judged."""
    f = indicators.features(Prices(b.p["close"], b.p["high"], b.p["low"], b.p["volume"]))
    f, names = {k: v.where(b.can) for k, v in f.items()}, list(b.can.columns)
    out = {}
    for key, score, hold in (("short score", scoring.short_score(f, names), 5), ("long score", scoring.long_score(f, names), 60)):
        s = score.where(b.can).to_numpy()
        r = b.judge(leaders(s[b.before], b.can.to_numpy()[b.before], b.grow, 10), np.ones(len(b.grow), bool), 10, hold)
        out[key] = r | dict(zip(("ic", "ic_t"), quality(b, s, hold)))
    return out


# ---------------------------------------------------------------- C: more of the S&P 500 while it is afraid
BORROW, SWITCH = 0.05, 0.001                             # cost of the extra money, a year; of putting it on or taking it off


def family_c(phase: str, chosen=None) -> dict:
    """The S&P 500 all the time, twice as much of it while S3 of the earlier test is on. Nothing to choose."""
    m = market()
    on = earlier.index_strategy("S3", m["price"], m["vix"])
    day = m["fund"].pct_change().fillna(0)
    both = day + on * (day - BORROW / 252) - on.diff().abs().fillna(0) * SWITCH
    use = slice(*(pd.Timestamp(d) for d in PERIOD["index"][phase]))
    path = lambda r: np.cumprod(np.append(1.0, 1 + r[use].to_numpy()))
    days = day[use].index
    r = verdict(path(both), {"S&P 500": path(day)}, ["S&P 500"], 5, (days[-1] - days[0]).days / 365.25)
    r |= {"extra_share_of_days": round(100 * float(on[use].mean()), 1), "times": int((on[use].diff() == 1).sum())}
    return {"result": r} | ({"pass": bool(r["t"] >= PASS and r["money"])} if phase == "locked" else
                            {"tried": 1, "chosen": "S3", "sits": bool(r["t"] >= GATE and r["money"])})


# ---------------------------------------------------------------- D and E: search over complete rules
COUNT, HELD = (3, 5, 10), {"coin": (1, 3, 7, 14), "stock": (5, 10, 20)}


def menu(b: Book) -> tuple[dict, dict, dict]:
    """What to rank by, which stocks to leave out, and when to stay in cash."""
    o, c, usd, can = b.open, b.close, b.usd, b.can
    r = c.pct_change(fill_method=None)
    mean = lambda n: c.rolling(n, min_periods=n).mean()
    spans, highs = ((1, 3, 7, 14, 28, 56), (30, 90)) if b.kind == "coin" else ((1, 3, 5, 10, 20, 60, 120), (60, 250))
    x = {f"ret{n}": c / c.shift(n) - 1 for n in spans} | {f"high{n}": c / c.rolling(n, min_periods=n).max() for n in highs}
    x |= {"rsi2": indicators.rsi(c, 2), "vol20": r.rolling(20, min_periods=20).std(), "best20": r.rolling(20, min_periods=20).max(),
          "surge": usd.rolling(3).mean() / usd.shift(3).rolling(20).mean(), "size": usd.rolling(30).median(),
          "ma20": c / mean(20) - 1, "ma50": c / mean(50) - 1}
    base = {"all": c.notna(), "above ma50": c > mean(50), "above ma200": c > mean(200)}
    up = lambda n: b.lead > b.lead.rolling(n).mean()
    ons = {"always": b.lead.notna(), "market above ma50": up(50), "market above ma200": up(200),
           "half above ma50": ((c > mean(50)) & can).sum(axis=1) / can.sum(axis=1).clip(lower=1) >= 0.5}
    if b.kind == "coin":
        base |= {"up 28 days": c > c.shift(28)}
        place = usd.rolling(30).median().where(can).rank(axis=1, ascending=False, method="first")
        cans = {f"{s} {k}": can & (place <= n) & v for s, n in (("top 20,", 20), ("top 50,", 50)) for k, v in base.items()}
    else:
        x |= {"mom_12_1": c.shift(20) / c.shift(250) - 1, "night20": (o / c.shift() - 1).rolling(20).sum(), "day20": (c / o - 1).rolling(20).sum()}
        base |= {"below ma200": c < mean(200)}
        cans = {k: can & v for k, v in base.items()}
        ons |= {"vix from 20": b.vix >= 20, "vix 5% above its 10-day average": b.vix >= 1.05 * b.vix.rolling(10).mean()}
    ranks = {k: (v.where(can).rank(axis=1, pct=True) - 0.5).to_numpy(np.float32)[b.before] for k, v in x.items()}
    return ranks, {k: v.to_numpy()[b.before] for k, v in cans.items()}, {k: v.to_numpy(bool)[b.before] for k, v in ons.items()}


def rankers(ranks: dict) -> list[tuple]:
    """Every trait both ways, and every pair of different traits in equal parts."""
    one = [(k, s) for k in ranks for s in (1, -1)]
    return [(a,) for a in one] + [(a, b) for a, b in combinations(one, 2) if a[0] != b[0]]


def neighbours(names: list[tuple]) -> np.ndarray:
    """A pair's neighbours are its two parts alone; a single trait's are all pairs it is part of."""
    near = np.zeros((len(names), len(names)))
    for i, a in enumerate(names):
        for j, c in enumerate(names):
            near[i, j] = len(a) != len(c) and (c[0] in a if len(c) == 1 else a[0] in c)
    return near / near.sum(1, keepdims=True)


@njit(parallel=True, cache=True)
def many(picks, grow, ons, jobs, costs, step, x, inv):
    """For many rules at once: t of the constant in a plain regression of weekly returns on x (quick, for the search
    only), and the value at the end."""
    w, m = x.shape
    out = np.zeros((len(jobs), 2))
    for q in prange(len(jobs)):
        line = pot(picks[jobs[q, 0]], grow, ons[jobs[q, 1]], jobs[q, 2], jobs[q, 3], costs[q])[0]
        y, xy, b, e = np.zeros(w), np.zeros(m), np.zeros(m), 0.0
        for i in range(w):
            y[i] = line[(i + 1) * step] / line[i * step] - 1
            for j in range(m):
                xy[j] += x[i, j] * y[i]
        for j in range(m):
            for k in range(m):
                b[j] += inv[j, k] * xy[k]
        for i in range(w):
            fit = 0.0
            for j in range(m):
                fit += x[i, j] * b[j]
            e += (y[i] - fit) ** 2
        s = e / (w - m) * inv[0, 0]
        out[q, 0], out[q, 1] = (b[0] / np.sqrt(s) if s > 1e-16 else 0.0), line[-1]
    return out


def search(kind: str, phase: str, chosen=None) -> dict:
    b = Book(kind, PERIOD[kind][phase])
    ranks, cans, ons = menu(b)
    score = lambda name: sum(s * ranks[k] for k, s in name)
    if phase == "locked":
        name, can, on, n, hold = chosen
        r = b.judge(leaders(score([tuple(a) for a in name]), cans[can], b.grow, 10), ons[on], n, hold)
        return {"result": r, "pass": bool(r["t"] >= PASS and r["money"])}
    names, shape = rankers(ranks), (len(cans), len(ons), len(COUNT), len(HELD[kind]))
    jobs = np.array(list(product(range(shape[0]), range(shape[1]), COUNT, HELD[kind])))
    costs = np.array([cost(kind, n) for n in jobs[:, 2]])
    week = lambda v: v[::STEP[kind]][1:] / v[::STEP[kind]][:-1] - 1
    x = np.column_stack([np.ones(len(b.grow) // STEP[kind]), *(week(b.others[m]) for m in MARKETS[kind])])
    inv, stack = np.linalg.inv(x.T @ x), np.stack(list(ons.values()))
    t, end = np.zeros((len(names), *shape)), np.zeros((len(names), *shape))
    for i, name in enumerate(names):
        v = score(name)
        picks = np.stack([leaders(v, can, b.grow, 10) for can in cans.values()])
        got = many(picks, b.grow, stack, jobs, costs, STEP[kind], x, inv)
        t[i], end[i] = got[:, 0].reshape(shape), got[:, 1].reshape(shape)
    s = smooth(t, neighbours(names))
    s[end <= max(v[-1] for v in b.others.values())] -= 100       # those that made less than the markets come last
    order = np.argsort(-s, axis=None)[:200]
    rule = lambda j: (lambda w: (names[w[0]], list(cans)[w[1]], list(ons)[w[2]], COUNT[w[3]], HELD[kind][w[4]]))(np.unravel_index(j, s.shape))
    best = rule(order[0])
    r = b.judge(leaders(score(best[0]), cans[best[1]], b.grow, 10), ons[best[2]], best[3], best[4])
    return {"tried": int(t.size), "chosen": best, "result": r, "sits": bool(r["t"] >= GATE and r["money"]),
            "with_neighbours": round(float(s.flat[order[0]]), 2), "made_more_than_the_markets": round(100 * float((s > -50).mean()), 1),
            "highest_t": round(float(t.max()), 2), "share_of_t_from_2": round(100 * float((t >= 2).mean()), 1),
            "next_best": [f"{rule(j)} | t {t.flat[j]:.2f}, with neighbours {s.flat[j]:.2f}" for j in order[1:6]]}


# ---------------------------------------------------------------- run
FAMILY = {"A": family_a, "B": family_b, "C": family_c, "D": lambda *a: search("stock", *a), "E": lambda *a: search("coin", *a)}


def run(phase: str, only: str = "ABCDE", out: Path = OUT) -> dict:
    done = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    if phase == "locked":
        if "locked" in done:
            raise SystemExit("the exam has been sat")
        only = [k for k, r in done["dev"].items() if r["sits"]]
        done["locked"] = {}
    for k in only:
        done.setdefault(phase, {})[k] = r = FAMILY[k](phase, *([done["dev"][k]["chosen"]] if phase == "locked" else []))
        print(k, NAMES[k], json.dumps(r, ensure_ascii=False, indent=1), flush=True)
        out.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    return done


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fetch":
        fetch()
    elif cmd in ("dev", "locked"):
        run(cmd, *sys.argv[2:3])
    else:
        raise SystemExit(__doc__)
