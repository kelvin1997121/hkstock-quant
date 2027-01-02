"""Two more benchmarks for the simulated account: part 2 of research/PREREG_2027-01-02_cost_benchmark_t.md.

  A  the same money put into the index of each stock's market at the same time, and taken out with it
  B  the same, with each amount multiplied by the stock's beta (calm stocks are held against less index)

Both keep the rest in cash, like the account. Everything is rebuilt from the account's fills and daily
closes up to the last day on which every session has finished, so nothing depends on when the page ran.
Shown only: the account's own benchmark and the verdict registered on 2026-11-15 do not use any of it.

  data/paper_bench.json   per buy: filled at the open or not, and the beta known before it
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import numpy as np

from . import measure, paper

BETA_DAYS, BETA_MIN = 120, 60
FETCH_DAYS = 260                                 # calendar days that surely hold 120 common sessions


def fund_fee(m: str, side: str, shares: float, value: float) -> float:
    """Fee for trading the index fund. Hong Kong ETFs pay no stamp duty."""
    f = paper.fee(m, side, shares, value)
    return f - math.ceil(value * 0.001) if m == "hk" else f


def beta(bars, ticker: str, m: str, before: date) -> float:
    """Slope of daily returns on the index over the last 120 common sessions before the buy, dividends
    included; 1 when fewer than 60 exist."""
    import pandas as pd
    s, x = bars.frames.get(ticker), bars.frames.get(paper.INDEX[m])
    if s is None or x is None:
        return 1.0
    d = pd.DataFrame({"c": s["Close"], "div": s["Dividends"] if "Dividends" in s else 0.0, "i": x["Close"]})
    d = d[(d.index < pd.Timestamp(before)) & d["c"].gt(0) & d["i"].gt(0)]
    r = pd.DataFrame({"s": (d["c"] + d["div"].fillna(0)) / d["c"].shift(1) - 1, "i": d["i"] / d["i"].shift(1) - 1})
    r = r.dropna().iloc[-BETA_DAYS:]
    var = r["i"].var()
    return float(r["s"].cov(r["i"]) / var) if len(r) >= BETA_MIN and var > 0 else 1.0


def _key(f: dict) -> str:
    return f"{f['date']}|{f['ticker']}|{f['why']}"


def _at_open(state: dict, bars, f: dict, m: str) -> bool:
    """The engine's own note on the position; only a later add-on buy has none and is read from its price."""
    rows = [p for t, p in state["positions"].items() if t == f["ticker"]] + [x for x in state["trades"] if x["ticker"] == f["ticker"]]
    first = [x for x in rows if x["opened"] == f["date"]]
    buys = [x for x in state["fills"] if x["side"] == "buy" and (x["ticker"], x["date"]) == (f["ticker"], f["date"])]
    if first and len(buys) == 1:
        return bool(first[0].get("entry_at_open", False))
    b = bars.get(f["ticker"], date.fromisoformat(f["date"]))
    return b is not None and any(abs(f["price"] - p) < 2e-4 for p in (b["o"], b["o"] * (1 + paper.SLIP[m])))


def learn_buys(store: dict, state: dict, bars, download=None) -> None:
    """Fix the two facts about each buy the first time it is seen."""
    box = store.setdefault("buys", {})
    new = [f for f in state["fills"] if f["side"] == "buy" and _key(f) not in box]
    if not new:
        return
    first = date.fromisoformat(min(f["date"] for f in new))
    want = sorted({f["ticker"] for f in new} | set(paper.INDEX.values()))
    old = (download or paper.download)(want, first - timedelta(days=FETCH_DAYS))
    for f in new:
        m = paper.market_of(f["ticker"])
        if f["ticker"] not in old.frames or paper.INDEX[m] not in old.frames:
            continue                             # a failed download is not a beta of 1: ask again next run
        box[_key(f)] = {"at_open": _at_open(state, bars, f, m),
                        "beta": round(beta(old, f["ticker"], m, date.fromisoformat(f["date"])), 3)}


def _calendar(bars, start: datetime, now: datetime) -> list[tuple[date, list[str]]]:
    """Dates since the start with the markets that traded, up to the last date with nothing unfinished."""
    days: dict[date, list[str]] = {}
    blocked = None
    # A date is not complete while another market's session for that date has yet to open.
    # Look ahead on the calendar only; the finished_at guard below still forbids future bars.
    for _, m, d in paper.sessions(start, now + timedelta(days=1)):
        if paper.finished_at(m, d) > now or (bars.get(paper.INDEX[m], d) is None
                                             and now - paper.finished_at(m, d) < timedelta(days=2)):
            blocked = min(blocked or d, d)
        elif bars.get(paper.INDEX[m], d) is not None:
            days.setdefault(d, []).append(m)
    return [(d, ms) for d, ms in sorted(days.items()) if blocked is None or d < blocked]


def account_path(state: dict, bars, days: list[date]) -> list[float]:
    """The account's equity at the close of each date, from its fills and dividends."""
    cash, held, out = state["capital"], {}, []
    fills, acts = list(state["fills"]), list(state.get("dividends", []))
    for d in days:
        iso = d.isoformat()
        for a in [a for a in acts if a["date"] <= iso]:
            if a["kind"] == "split" and a["ticker"] in held:
                held[a["ticker"]] = round(held[a["ticker"]] * a["ratio"])
            elif a["kind"] == "div":
                cash += a["net_hkd"]
        acts = [a for a in acts if a["date"] > iso]
        for f in [f for f in fills if f["date"] <= iso]:
            fx = f["fx"] if paper.market_of(f["ticker"]) == "us" else 1.0
            sign = 1 if f["side"] == "buy" else -1
            cash -= sign * f["shares"] * f["price"] * fx + f["fee_hkd"]
            held[f["ticker"]] = held.get(f["ticker"], 0) + sign * f["shares"]
        fills = [f for f in fills if f["date"] > iso]
        value = 0.0
        for t, n in held.items():
            if n:
                px = bars.last_close(t, d)[0]
                value += n * (px or 0.0) * (bars.fx(d) if paper.market_of(t) == "us" else 1.0)
        out.append(cash + value)
    return out


def index_path(state: dict, bars, days: list[date], buys: dict, use_beta: bool, costs: bool, from_open: bool) -> list[float]:
    """Equity of an account that buys the index instead, with the same money on the same days."""
    cash, held, shares, out = state["capital"], {}, {}, []          # held: index units by ticker
    events = [(f["date"], 1, f) for f in state["fills"]] + [(a["date"], 0, a) for a in state.get("dividends", [])
                                                           if a["kind"] == "split"]
    events.sort(key=lambda e: e[:2])
    for d in days:
        iso = d.isoformat()
        for m in ("hk", "us"):                   # the index fund's dividend, for units held overnight
            amt = bars.actions(paper.BENCH_ETF[m], d)[0]
            units = sum(u for t, u in held.items() if paper.market_of(t) == m)
            if amt and units:
                etf = bars.last_close(paper.BENCH_ETF[m], d - timedelta(days=1))[0]
                level = bars.last_close(paper.INDEX[m], d - timedelta(days=1))[0]
                if etf and level:
                    cash += units * level * amt / etf * (1 - paper.DIV_TAX[m]) * (bars.fx(d) if m == "us" else 1.0)
        while events and events[0][0] <= iso:
            _, kind, f = events.pop(0)
            t = f["ticker"]
            if kind == 0:
                if t in shares:
                    shares[t] = round(shares[t] * f["ratio"])
                continue
            m = paper.market_of(t)
            fx = f["fx"] if m == "us" else 1.0
            day = date.fromisoformat(f["date"])
            b = bars.get(paper.INDEX[m], day)
            if f["side"] == "buy":
                known = buys[_key(f)]
                value = f["shares"] * f["price"] * (known["beta"] if use_beta else 1.0)
                level = b["o"] if from_open or known["at_open"] else b["c"]
                held[t] = held.get(t, 0.0) + value / level
                shares[t] = shares.get(t, 0) + f["shares"]
                cash -= value * fx
                side = "buy"
            else:
                part = held[t] * f["shares"] / shares[t]
                value = part * b["c"]
                held[t] -= part
                shares[t] -= f["shares"]
                cash += value * fx
                side = "sell"
            if costs and value:
                etf = bars.last_close(paper.BENCH_ETF[m], day)[0]
                cash -= (fund_fee(m, side, abs(value) / etf, abs(value)) + abs(value) * paper.SLIP[m]) * fx
        out.append(cash + sum(u * bars.last_close(paper.INDEX[m], d)[0] * (bars.fx(d) if m == "us" else 1.0)
                              for m in ("hk", "us") for t, u in held.items() if u and paper.market_of(t) == m))
    return out


def half_half(state: dict, bars, upto: date, calendar) -> float:
    """The account's own benchmark (paper.benchmark), stopped at a date."""
    parts = []
    for m in ("hk", "us"):
        first = next((d for d, ms in calendar if m in ms), None)
        if first is None:
            parts.append(1.0)
            continue
        income = 0.0
        for d in [d for d, ms in calendar if first < d <= upto]:
            amt = bars.actions(paper.BENCH_ETF[m], d)[0]
            px = bars.last_close(paper.BENCH_ETF[m], d - timedelta(days=1))[0]
            income += amt / px if amt and px else 0.0
        parts.append(bars.last_close(paper.INDEX[m], upto)[0] / bars.get(paper.INDEX[m], first)["o"]
                     + income * (1 - paper.DIV_TAX[m]))
    return state["capital"] * sum(parts) / 2


def compare(state: dict, bars, store: dict, now: datetime) -> dict | None:
    """The three registered differences, in percent of the starting capital."""
    cal = _calendar(bars, paper.parse_t(state["start"]), now)
    if not cal:
        return None
    days = [d for d, _ in cal]
    last = days[-1].isoformat()
    buys = store.get("buys", {})
    if any(f["side"] == "buy" and f["date"] <= last and _key(f) not in buys for f in state["fills"]):
        return None                              # a beta is still missing: show nothing rather than a guess
    cap = state["capital"]
    acct = account_path(state, bars, days)
    pc = lambda v: round(v / cap * 100, 2)
    own = half_half(state, bars, days[-1], cal)
    closed = sum(t["closed"] <= last for t in state["trades"])
    out = {"asof": last, "account": pc(acct[-1] - cap), "half_half": pc(own - cap), "closed": closed,
           "enough": closed >= paper.VERDICT_MIN}
    ahead = []
    for name, from_open in (("main", False), ("from_open", True)):
        path = lambda b, c: index_path(state, bars, days, buys, b, c, from_open)
        a, b = path(False, True), path(True, True)
        gap = np.diff(np.array([0.0] + [x - y for x, y in zip(acct, b)])) / cap * 100
        se = measure.newey_west_se(gap)
        half = None if se is None else 1.96 * se * len(gap)
        total = pc(acct[-1] - b[-1])
        ahead.append(acct[-1] > b[-1])
        out[name] = {"a": pc(a[-1] - cap), "b": pc(b[-1] - cap), "a_free": pc(path(False, False)[-1] - cap),
                     "b_free": pc(path(True, False)[-1] - cap), "timing": pc(a[-1] - own),
                     "calm": pc(b[-1] - a[-1]), "choice": total,
                     "lo": None if half is None else round(total - half, 2),
                     "hi": None if half is None else round(total + half, 2)}
    out["ahead_both"] = all(ahead)
    return out


def update(state: dict, bars, now: datetime) -> dict | None:
    path = paper.STATE.with_name("paper_bench.json")
    store = paper.read_json(path, {})
    learn_buys(store, state, bars)
    paper.write_json(path, store)
    return compare(state, bars, store, now)
