"""The trade-plan record as one daily portfolio: part 3 of research/PREREG_2027-01-02_cost_benchmark_t.md.

Plans, fills and exits are those of plans.py. This module only keeps, for plans recorded from the day it
went live, what each finished plan made on every session, so that overlapping trades are not mistaken
for separate evidence. plan_log.json is read and never changed here.

  data/plan_daily.json   per market: session dates, and each finished plan's result by session
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from . import measure, paper

STORE = paper.DATA / "plan_daily.json"
COHORT = {"hk": "hk_ct_v1", "us": "us_ct_v1"}
HK_SOURCE = "hk_grid_v1"                         # Hong Kong plans must come from the checked price grid
MIN_DAYS, MIN_TRADES = 120, 150


def _index_moves(bars, m: str, d_in: date, d_out: date, days: list[date], from_open: bool) -> dict:
    """The same money in the index, by session, dividends included and no costs."""
    ix, etf = paper.INDEX[m], paper.BENCH_ETF[m]
    first = bars.get(ix, d_in)
    base = first["o"] if from_open else first["c"]
    out = {d_in.isoformat(): first["c"] / base - 1}
    prev = first["c"]
    for d in days:
        if not d_in < d <= d_out:
            continue
        b = bars.get(ix, d)
        gain = 0.0 if b is None else b["c"] - prev
        div = bars.actions(etf, d)[0]
        if div:
            px = bars.last_close(etf, d - timedelta(days=1))[0]
            if px:
                gain += div / px * (1 - paper.DIV_TAX[m]) * prev
        out[d.isoformat()] = gain / base
        prev = prev if b is None else b["c"]
    return out


def path(rec: dict, out: dict, bars, m: str, days: list[date]) -> dict | None:
    """Daily results of one completed plan as shares of the money put in: [stock after costs, index from
    the registered point of the fill day, index from that day's open]. None when the index is missing."""
    from . import plans                           # plans.py calls this module
    d_in, d_out, t = date.fromisoformat(out["in"]), date.fromisoformat(out["out"]), rec["t"]
    if bars.get(paper.INDEX[m], d_in) is None or bars.get(paper.INDEX[m], d_out) is None:
        return None
    entry, exit_px = out["entry"], out["exit"]
    sh = plans.NOTIONAL[m] / entry
    stock, prev = {}, entry
    for d in [d for d in days if d_in <= d <= d_out]:
        b = bars.get(t, d)
        gain = 0.0
        if d > d_in:
            gain += bars.actions(t, d)[0] * (1 - paper.DIV_TAX[m])
        else:
            gain -= paper.fee(m, "buy", sh, sh * entry) / sh
        if d == d_out:
            gain += exit_px - prev - paper.fee(m, "sell", sh, sh * exit_px) / sh
        elif b is not None:                       # no bar: the last value is carried
            gain += b["c"] - prev
            prev = b["c"]
        stock[d.isoformat()] = gain / entry
    reg = _index_moves(bars, m, d_in, d_out, days, bool(out.get("at_open")))
    opn = _index_moves(bars, m, d_in, d_out, days, True)
    return {d: [round(v, 7), round(reg.get(d, 0.0), 7), round(opn.get(d, 0.0), 7)] for d, v in stock.items()}


def eligible(m: str, day: str, e: dict, start: date) -> bool:
    return date.fromisoformat(day) >= start and (m != "hk" or e.get("cohort") == HK_SOURCE)


def owed(store: dict, log: dict, m: str, start: date) -> list[tuple[str, dict]]:
    """Completed plans of the new sample that have no daily result yet."""
    have = (store.get(m) or {}).get("plans", {})
    return [(day, r) for day, e in log.get(m, {}).items() if eligible(m, day, e, start) for r in e["plans"]
            if (r.get("out") or {}).get("final") and r["out"].get("status") == "done" and f"{day}|{r['t']}" not in have]


def note(store: dict, log: dict, m: str, bars, done: date, start: date) -> None:
    """Keep the daily results of plans that have just become final. Called while their prices are at hand."""
    box = store.setdefault(m, {"sessions": [], "plans": {}})
    ix = bars.frames.get(paper.INDEX[m])
    days = [] if ix is None else [ts.date() for ts in ix.index
                                  if start <= ts.date() <= done and bars.get(paper.INDEX[m], ts.date())]
    box["sessions"] = sorted(set(box["sessions"]) | {d.isoformat() for d in days})
    known = [date.fromisoformat(d) for d in box["sessions"]]
    for day, rec in owed(store, log, m, start):
        p = path(rec, rec["out"], bars, m, known) if rec["t"] in bars.frames else None
        if p is None:
            print(f"::warning::plans {m}: no prices for {day} {rec['t']}; its daily result waits")
        else:
            box["plans"][f"{day}|{rec['t']}"] = p


def summarise(log: dict, store: dict, m: str, start: date) -> dict:
    """Figures over the leading signal days whose plans are all finished, at most the first 120."""
    box = store.get(m) or {"sessions": [], "plans": {}}
    count = {"plans": 0, "invalid": 0, "void": 0, "unfilled": 0, "split": 0, "done": 0}
    days_logged, signal_days, complete, trades = 0, 0, True, []
    series: list[dict] = [{}, {}, {}]
    for day, e in sorted(log.get(m, {}).items()):
        if not eligible(m, day, e, start):
            continue
        days_logged += 1
        recs = [(r, r.get("out") or {}) for r in e["plans"]]
        valid = [(r, o) for r, o in recs if o.get("status") != "invalid"]
        ready = all(o.get("final") and (o.get("status") != "done" or f"{day}|{r['t']}" in box["plans"]) for r, o in recs)
        if not ready:
            complete = False                       # a later day may not jump ahead of an unfinished one
        if not complete or signal_days >= MIN_DAYS:
            continue
        count["plans"] += len(recs)
        count["invalid"] += len(recs) - len(valid)
        if not valid:
            continue
        signal_days += 1
        for r, o in valid:
            count[o["status"]] += 1
            if o["status"] != "done":
                continue                           # its share of the day's money stays in cash
            trades.append(o)
            for d, (got, reg, opn) in box["plans"][f"{day}|{r['t']}"].items():
                for s, v in zip(series, (got, got - reg, got - opn)):
                    s[d] = s.get(d, 0.0) + v / len(valid)
    out = {**count, "start": start.isoformat(), "days_logged": days_logged, "signal_days": signal_days}
    fillable = count["done"] + count["unfilled"] + count["void"]
    out["fill_rate"] = round(count["done"] / fillable, 3) if fillable else None
    out["win_rate"] = round(sum(o["net"] > 0 for o in trades) / len(trades), 3) if trades else None
    vb = [o["net"] - o["base"]["net"] for o in trades if (o.get("base") or {}).get("net") is not None]
    out["vs_base_mean"] = round(sum(vb) / len(vb), 4) if vb else None
    by = {}
    for o in trades:
        by.setdefault(o["why"], []).append(o["net"])
    out["by_exit"] = {k: {"n": len(v), "avg": round(sum(v) / len(v), 4)} for k, v in sorted(by.items())}
    span = [d for d in box["sessions"] if series[0] and min(series[0]) <= d <= max(series[0])]
    out["sessions"] = len(span)
    for name, s in zip(("net", "excess", "excess_open"), series):
        p = measure.portfolio_t([s.get(d, 0.0) for d in span])
        out[name] = {"mean": round(p["sum"] / signal_days, 5) if signal_days else None, "t": p["t"], "t_nw": p["t_nw"]}
    return out


def verdict(s: dict) -> dict | None:
    """The registered verdict, or None before 120 complete signal days and 150 completed trades."""
    if s["signal_days"] < MIN_DAYS or s["done"] < MIN_TRADES:
        return None
    tests = [s["net"], s["excess"], s["excess_open"]]
    ok = all(x["t"] is not None and x["mean"] > 0 and x["t"] >= measure.T_PASS for x in tests)
    return {"pass": ok, **{k: s[k] for k in ("signal_days", "done", "sessions", "net", "excess", "excess_open",
                                             "win_rate", "fill_rate")}}


def build_view(log: dict, store: dict, starts: dict, now: datetime) -> dict:
    rows = {}
    for m, start in starts.items():
        s = summarise(log, store, m, start)
        frozen = store.setdefault("verdict", {}).get(COHORT[m])
        if frozen is None:
            v = verdict(s)
            if v is not None:
                frozen = store["verdict"][COHORT[m]] = {"taken": paper.hkt_str(now), **v}     # taken once
        rows[COHORT[m]] = {**s, "verdict": frozen}
    return {"min_days": MIN_DAYS, "min_trades": MIN_TRADES, "markets": rows}
