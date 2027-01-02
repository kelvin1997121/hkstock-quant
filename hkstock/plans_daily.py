"""The trade-plan record as one daily portfolio: part 3 of research/PREREG_2027-01-02_cost_benchmark_t.md.

Plans, fills and exits are those of plans.py. This module only keeps, for plans recorded from the day it
went live, what each finished plan made on every session, so that overlapping trades are not mistaken
for separate evidence. plan_log.json is read and never changed here.

  data/plan_daily.json   per market: session dates, and each finished plan's result by session
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime, timedelta

from . import measure, paper

STORE = paper.DATA / "plan_daily.json"
COHORT = {"hk": "hk_ct_v1", "us": "us_ct_v1"}
HK_SOURCE = "hk_grid_v1"                         # Hong Kong plans must come from the checked price grid
MIN_DAYS, MIN_TRADES = 120, 150
PATH_POLICY = "calendar-complete-v2"
CASH_STATUSES = {"unfilled", "void", "split"}


def _index_moves(bars, m: str, d_in: date, d_out: date, days: list[date], from_open: bool) -> dict:
    """The same money in the index, by session, dividends included and no costs."""
    ix, etf = paper.INDEX[m], paper.BENCH_ETF[m]
    first = bars.get(ix, d_in)
    base = first["o"] if from_open else first["c"]
    out = {d_in.isoformat(): first["c"] / base - 1}
    prev = first["c"]
    previous_session = d_in
    for d in days:
        if not d_in < d <= d_out:
            continue
        b = bars.get(ix, d)
        gain = 0.0 if b is None else b["c"] - prev
        div = bars.actions(etf, d)[0]
        if div:
            # The denominator is the verified prior held session, never an unverified latest close.
            prior = _finite_bar(bars, etf, previous_session)
            if prior is None:
                raise ValueError("missing prior scheduled benchmark fund close")
            gain += div / prior["c"] * (1 - paper.DIV_TAX[m]) * prev
        out[d.isoformat()] = gain / base
        prev = prev if b is None else b["c"]
        previous_session = d
    return out


def _expected(m: str, a: date, b: date) -> list[date]:
    return [a + timedelta(days=i) for i in range((b - a).days + 1)
            if paper.is_trading(m, a + timedelta(days=i))]


def _digest(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def _finite_bar(bars, t, d):
    b = bars.get(t, d)
    return b if (b is not None and all(math.isfinite(x) and x > 0 for x in b.values())
                 and b["l"] <= min(b["o"], b["c"]) <= max(b["o"], b["c"]) <= b["h"]) else None


def _unexpected_closed_rows(frame, m, a, b):
    """Unioned multi-market frames may contain all-NA/zero rows on closed days, not prices/actions."""
    for ts in frame.index:
        if a <= ts.date() <= b and not paper.is_trading(m, ts.date()):
            r = frame.loc[ts]
            for k in ("Open", "High", "Low", "Close", "Dividends", "Stock Splits"):
                if k in r:
                    v = float(r[k])
                    if not math.isnan(v) and v != 0:
                        return True
    return False


def _source_observation(bars, m: str, t: str, a: date, b: date, days: list[date]) -> dict | None:
    """Require actual observations on each scheduled date. No independent suspension/closure receipt
    is available here; absence must wait, not be treated as a known suspension."""
    import pandas as pd
    ix, etf = paper.INDEX[m], paper.BENCH_ETF[m]
    expected = _expected(m, a, b)
    if not expected or expected[0] != a or expected[-1] != b or days != expected:
        return None
    rows = {}
    try:
        for ticker in (t, ix, etf):
            frame = bars.frames.get(ticker)
            if frame is None or not frame.index.is_unique or not frame.index.is_monotonic_increasing:
                return None
            # A source row on a closed day is inconsistent, not a new exchange session.
            if _unexpected_closed_rows(frame, m, a, b):
                return None
        for d in expected:
            obs = []
            for ticker in (t, ix, etf):
                bar = _finite_bar(bars, ticker, d)
                if bar is None:
                    return None
                action = None
                if ticker != ix:
                    r = bars.frames[ticker].loc[pd.Timestamp(d)]
                    action = [float(r[k]) for k in ("Dividends", "Stock Splits")]
                    if not all(math.isfinite(v) and v >= 0 for v in action):
                        return None
                    if action[1] not in (0.0, 1.0):
                        return None
                obs.append([ticker, bar, action])
            rows[d.isoformat()] = obs
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return rows


def _execution_observation(bars, m, rec, out, signal, observations):
    """Local current rows must support the original limit-fill and stop/target/expiry semantics.
    Do not manufacture or change the locked outcome when a later source revision conflicts."""
    from . import plans
    import pandas as pd
    try:
        a, b = date.fromisoformat(out["in"]), date.fromisoformat(out["out"])
        ticker = rec["t"]
        attempts = _expected(m, signal + timedelta(days=1), a)
        if not attempts or attempts[-1] != a or len(attempts) > plans.VALID_DAYS:
            return None
        frame = bars.frames[ticker]
        if not frame.index.is_unique or not frame.index.is_monotonic_increasing or _unexpected_closed_rows(frame, m, signal + timedelta(days=1), a):
            return None
        rows = {}
        for d in attempts:
            bar = _finite_bar(bars, ticker, d)
            if bar is None or bar["o"] <= rec["stop"]:
                return None
            r = frame.loc[pd.Timestamp(d)]
            actions = [float(r[k]) for k in ("Dividends", "Stock Splits")]
            if not all(math.isfinite(v) and v >= 0 for v in actions) or actions[1] not in (0., 1.):
                return None
            rows[d.isoformat()] = [bar, actions]
            price = paper._limit_buy(bar, rec["eh"])
            if d < a:
                if price is not None:
                    return None
            elif (price is None or round(price, 4) != out["entry"] or
                  not isinstance(out.get("at_open"), bool) or out["at_open"] != (price == bar["o"])):
                return None
        # Replay the original *decision rules* on observed held dates solely to check that the
        # frozen execution is possible. No new trade, fill, timing or outcome is substituted.
        for j, (d, row) in enumerate(observations.items()):
            bar = row[0][1]
            exit_px, why = None, None
            if bar["l"] <= rec["stop"]:
                exit_px, why = min(bar["o"], rec["stop"]) * (1 - paper.SLIP[m]), "止蝕"
            elif j > 0 or out["at_open"]:
                px = paper._limit_sell(bar, rec["t1"])
                if px is not None:
                    exit_px, why = px, "到目標"
            if exit_px is None and j == plans.HOLD_DAYS - 1:
                exit_px, why = bar["c"] * (1 - paper.SLIP[m]), "到期"
            if d == b.isoformat():
                if exit_px is None or why != out["why"] or round(exit_px, 4) != out["exit"]:
                    return None
            elif exit_px is not None:
                return None
        return rows
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _consistent_outcome(m, out, path, observations):
    """The immutable trade result used prices before rounding to 4 decimals, then net to 5.
    Bound that rounding and fee rounding, not a later changed dividend or endpoint receipt."""
    from . import plans
    try:
        e, x = float(out["entry"]), float(out["exit"])
        n = plans.NOTIONAL[m]
        el, eh, xl, xh = e - .00005, e + .00005, x - .00005, x + .00005
        if el <= 0 or xl <= 0 or not all(math.isfinite(v) for v in (e, x, float(out["net"]))):
            return False
        rows = list(observations.values())
        div = math.fsum(r[0][2][0] * (1 - paper.DIV_TAX[m]) for r in rows[1:])
        sl, sh = n / eh, n / el
        low_fee = paper.fee(m, "buy", sl, n - 1e-8) + paper.fee(m, "sell", sl, sl * xl - 1e-8)
        high_fee = paper.fee(m, "buy", sh, n + 1e-8) + paper.fee(m, "sell", sh, sh * xh + 1e-8)
        low = (xl + div) / eh - 1 - high_fee / n
        high = (xh + div) / el - 1 - low_fee / n
        if not low - .000005001 <= float(out["net"]) <= high + .000005001:
            return False
        if abs(math.fsum(v[0] for v in path.values()) - plans._net(m, e, x, div)) > len(path) * .00000005 + 1e-10:
            return False
        # A legacy comparator is open-to-close without dividends. Missing at trade finalization
        # is not a value: later actual index evidence may complete a not-yet-stored daily path.
        first, last = rows[0][1][1], rows[-1][1][1]
        return out.get("idx") is None or out["idx"] == round(last["c"] / first["o"] - 1, 5)
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
        return False


def path(rec: dict, out: dict, bars, m: str, days: list[date]) -> dict | None:
    """Daily results of one completed plan as shares of the money put in: [stock after costs, index from
    the registered point of the fill day, index from that day's open]. None when evidence is incomplete."""
    from . import plans                           # plans.py calls this module
    d_in, d_out, t = date.fromisoformat(out["in"]), date.fromisoformat(out["out"]), rec["t"]
    held = [d for d in days if d_in <= d <= d_out]
    if _source_observation(bars, m, t, d_in, d_out, held) is None:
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


def _can_mark(store, m):
    box = store.get(m)
    return ((box is None or box == {"sessions": [], "plans": {}}) and
            store.get("verdict", {}).get(COHORT[m]) is None)


def _marked_box(store, m):
    box = store.get(m)
    if box is not None and box.get("path_policy") == PATH_POLICY:
        return box
    if not _can_mark(store, m):
        return None
    box = store.setdefault(m, {"sessions": [], "plans": {}})
    box.update(path_policy=PATH_POLICY, path_receipts={}, cash_receipts={}, selection_receipts={})
    return box


def owed(store: dict, log: dict, m: str, start: date) -> list[tuple[str, dict]]:
    """Missing new evidence, including a final cash decision. Old unversioned paths are not relabelled."""
    box = store.get(m) or {}
    have, cash = box.get("plans", {}), box.get("cash_receipts", {})
    new = box.get("path_policy") == PATH_POLICY or _can_mark(store, m)
    return [(day, r) for day, e in log.get(m, {}).items() if eligible(m, day, e, start) for r in e["plans"]
            if (r.get("out") or {}).get("final") and
            ((r["out"].get("status") == "done" and f"{day}|{r['t']}" not in have)
             or (new and r["out"].get("status") in CASH_STATUSES and f"{day}|{r['t']}" not in cash))]



def note_selection(store, log, m, d, now, start):
    """Record only the first-write published empty-list observation. There is currently no explicit
    publisher authority that distinguishes true no-selection from missing eligible feature inputs,
    so this is labelled unknown and never a zero-return signal or silently skipped day."""
    from . import market_days
    day = d.get("asof")
    e = log.get(m, {}).get(day)
    if not e or e["plans"] or not eligible(m, day, e, start):
        return
    box = _marked_box(store, m)
    if box is None or day in box["selection_receipts"]:
        return
    try:
        dt = date.fromisoformat(day)
        market = d.get("market") or {}
        updated = datetime.strptime(d["updated"], "%Y-%m-%d %H:%M").replace(tzinfo=paper.HKT)
        hm = market_days.analysis_end_hm(m, market_days.is_early_close(m, dt))
        close = paper.local_dt(m, dt, hm // 100, hm % 100)
        if (not paper.is_trading(m, dt) or d.get("session") != "收市後" or market.get("key") != m or
                market.get("evaluation_asof") != day or not close <= updated <= now or
                e.get("logged") != paper.iso(now) or not isinstance(d.get("short"), list) or d["short"] or
                not isinstance(d.get("tech"), list) or d["tech"] or not isinstance(d.get("stocks"), dict) or
                not isinstance(market.get("evaluation_universe"), list)):
            return
        box["selection_receipts"][day] = {
            "policy": PATH_POLICY, "status": "unknown-empty-selection", "logged": e["logged"],
            "published_at_reported": d["updated"], "snapshot_sha256": _digest(d),
            "record_sha256": _digest(e)}
    except (KeyError, TypeError, ValueError, OverflowError):
        return


def _cash_observation(bars, m, rec, signal, done):
    """Validate a final unfilled/void/split status on the earliest complete scheduled native replay.
    It is evidence only, not a new or amended trade. Cash has no ETF exposure."""
    from . import plans
    import pandas as pd
    try:
        ticker, ix = rec["t"], paper.INDEX[m]
        frames = bars.frames
        for t in (ticker, ix):
            if t not in frames or not frames[t].index.is_unique or not frames[t].index.is_monotonic_increasing:
                return None
        out = rec["out"]
        prefix = _expected(m, signal + timedelta(days=1), done)[:plans.VALID_DAYS + plans.HOLD_DAYS - 1]
        rows = {}
        for d in prefix:
            stock, index = _finite_bar(bars, ticker, d), _finite_bar(bars, ix, d)
            if stock is None or index is None:
                return None
            r = frames[ticker].loc[pd.Timestamp(d)]
            actions = [float(r[k]) for k in ("Dividends", "Stock Splits")]
            if not all(math.isfinite(v) and v >= 0 for v in actions):
                return None
            rows[d.isoformat()] = [ticker, stock, actions, ix, index]
            if any(_unexpected_closed_rows(frames[t], m, signal + timedelta(days=1), d) for t in (ticker, ix)):
                return None
            replay = plans.simulate(rec, bars, m, signal, d)
            if replay is None or not replay.get("final"):
                continue
            # Only originally missing benchmark endpoint comparison may be locally recovered.
            # It is not written into the locked outcome, and contributes no cash return.
            if (out.get("base") or {}).get("idx") is None and isinstance(out.get("base"), dict) and isinstance(replay.get("base"), dict):
                replay = {**replay, "base": {**replay["base"], "idx": None}}
            if replay != out:
                return None
            return rows if out.get("status") in CASH_STATUSES else None
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
        return None
    return None


def _ready_cash(box, m, day, rec, out):
    key = f"{day}|{rec['t']}"
    try:
        r = box["cash_receipts"][key]
        cutoff, through = date.fromisoformat(r["cutoff"]), date.fromisoformat(r["through"])
        evaluated, observed = paper.parse_t(r["evaluated_at"]), paper.parse_t(r["observed_at"])
        expected = [d.isoformat() for d in _expected(m, date.fromisoformat(day) + timedelta(days=1), through)]
        return (r["policy"] == PATH_POLICY and r["status"] == out["status"]
                and date.fromisoformat(day) < through <= cutoff
                and paper.finished_at(m, cutoff) <= evaluated <= observed
                and expected and expected == r["sessions"] and set(expected) <= set(box["sessions"])
                and r["outcome_sha256"] == _digest(out) and r["plan_sha256"] == _digest(rec)
                and len(r["source_sha256"]) == 64
                and all(c in "0123456789abcdef" for c in r["source_sha256"]))
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return False

def note(store: dict, log: dict, m: str, bars, done: date, start: date, *,
         evaluated_at: datetime, observed_at: datetime) -> None:
    """Keep only fully observed daily paths, with a local post-download observation receipt.
    Existing unversioned stores are never relabelled or overwritten."""
    if (evaluated_at.tzinfo is None or observed_at.tzinfo is None or observed_at < evaluated_at
            or paper.finished_at(m, done) > evaluated_at):
        return
    ix = bars.frames.get(paper.INDEX[m])
    if ix is None or not ix.index.is_unique or not ix.index.is_monotonic_increasing:
        return
    box = _marked_box(store, m)
    if box is None:
        return
    try:
        days = [ts.date() for ts in ix.index if start <= ts.date() <= done
                and paper.is_trading(m, ts.date()) and _finite_bar(bars, paper.INDEX[m], ts.date())]
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return
    box["sessions"] = sorted(set(box["sessions"]) | {d.isoformat() for d in days})
    for day, rec in owed(store, log, m, start):
        out = rec["out"]
        key = f"{day}|{rec['t']}"
        if out.get("status") in CASH_STATUSES:
            rows = _cash_observation(bars, m, rec, date.fromisoformat(day), done)
            if rows is None:
                print(f"::warning::plans {m}: unverified frozen cash decision for {day} {rec['t']}; waits")
                continue
            box["cash_receipts"][key] = {
                "policy": PATH_POLICY, "status": out["status"], "cutoff": done.isoformat(),
                "through": list(rows)[-1], "sessions": list(rows), "evaluated_at": paper.iso(evaluated_at),
                "observed_at": paper.iso(observed_at), "source_sha256": _digest(rows),
                "outcome_sha256": _digest(out), "plan_sha256": _digest(rec)}
            continue
        a, b = date.fromisoformat(out["in"]), date.fromisoformat(out["out"])
        if key in box["path_receipts"] or not date.fromisoformat(day) < a <= b <= done:
            continue
        expected = _expected(m, a, b)
        observations = _source_observation(bars, m, rec["t"], a, b, expected)
        attempts = _execution_observation(bars, m, rec, out, date.fromisoformat(day), observations) if observations is not None else None
        p = path(rec, out, bars, m, expected) if attempts is not None else None
        if p is None or not _consistent_outcome(m, out, p, observations):
            print(f"::warning::plans {m}: incomplete or inconsistent path evidence for {day} {rec['t']}; waits")
            continue
        receipt = {"policy": PATH_POLICY, "cutoff": done.isoformat(),
                   "evaluated_at": paper.iso(evaluated_at), "observed_at": paper.iso(observed_at),
                   "source_sha256": _digest({"attempts": attempts, "held": observations}), "outcome_sha256": _digest(out),
                   "plan_sha256": _digest(rec), "path_sha256": _digest(p), "sessions": list(p)}
        box["plans"][key], box["path_receipts"][key] = p, receipt


def _ready_path(box, m, day, rec, out):
    key = f"{day}|{rec['t']}"
    if key not in box["plans"]:
        return False
    if box.get("path_policy") != PATH_POLICY:
        return True                           # the unversioned historical display is unchanged
    try:
        p = box["plans"][key]
        r = box["path_receipts"][key]
        a, b = date.fromisoformat(out["in"]), date.fromisoformat(out["out"])
        cutoff = date.fromisoformat(r["cutoff"])
        evaluated, observed = paper.parse_t(r["evaluated_at"]), paper.parse_t(r["observed_at"])
        expected = [d.isoformat() for d in _expected(m, a, b)]
        return (r["policy"] == PATH_POLICY and date.fromisoformat(day) < a <= b <= cutoff
                and paper.finished_at(m, cutoff) <= evaluated <= observed
                and expected == list(p) == r["sessions"] and expected[0] == out["in"]
                and expected[-1] == out["out"] and set(expected) <= set(box["sessions"])
                and r["outcome_sha256"] == _digest(out) and r["plan_sha256"] == _digest(rec)
                and r["path_sha256"] == _digest(p)
                and len(r["source_sha256"]) == 64
                and all(c in "0123456789abcdef" for c in r["source_sha256"]))
    except (KeyError, ValueError, TypeError, IndexError, AttributeError):
        return False


def _plan_portfolio_t(series) -> dict:
    """Exact decision statistics for the new ct plan cohorts only.

    An exactly constant series has no defined t. Center at a sample before
    computing variance to keep near-constant but distinct sessions distinct.
    """
    vals = list(series)
    n = len(vals)
    empty = {"sum": None, "t": None, "t_nw": None}
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) for v in vals):
        return empty
    try:
        total = math.fsum(vals)
        out = {**empty, "sum": total}
        if n < 3 or min(vals) == max(vals):
            return out
        offset = [v - vals[0] for v in vals]
        center = math.fsum(offset) / n
        dev = [v - center for v in offset]
        sd = math.sqrt(math.fsum(v * v for v in dev) / (n - 1))
        if not math.isfinite(sd) or sd <= 0:
            return out
        t = (total / n) / sd * math.sqrt(n)
        se = measure.newey_west_se(dev)
        tn = (total / n) / se if se else None
        return {"sum": total, "t": t if math.isfinite(t) else None,
                "t_nw": tn if tn is not None and math.isfinite(tn) else None}
    except (OverflowError, ValueError):
        return empty


def summarise(log: dict, store: dict, m: str, start: date) -> dict:
    """Figures over the leading signal days whose plans are all finished, at most the first 120."""
    box = store.get(m) or {"sessions": [], "plans": {}}
    count = {"plans": 0, "invalid": 0, "void": 0, "unfilled": 0, "split": 0, "done": 0}
    days_logged, signal_days, complete, trades = 0, 0, True, []
    path_pending, selection_pending = False, False
    series: list[dict] = [{}, {}, {}]
    for day, e in sorted(log.get(m, {}).items()):
        if not eligible(m, day, e, start):
            continue
        days_logged += 1
        recs = [(r, r.get("out") or {}) for r in e["plans"]]
        valid = [(r, o) for r, o in recs if o.get("status") != "invalid"]
        marked = box.get("path_policy") == PATH_POLICY
        def verified(r, o):
            status = o.get("status")
            if status == "done":
                return _ready_path(box, m, day, r, o)
            if not marked or status == "invalid":
                return True
            return status in CASH_STATUSES and _ready_cash(box, m, day, r, o)
        missing_path = any(o.get("final") and not verified(r, o) for r, o in recs)
        unknown_selection = marked and not recs
        if marked and complete and signal_days < MIN_DAYS:
            path_pending = path_pending or missing_path or unknown_selection
            selection_pending = selection_pending or unknown_selection
        ready = all(o.get("final") for _, o in recs) and not missing_path and not unknown_selection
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
    if box.get("path_policy") == PATH_POLICY:
        # The registered interval counts every session, including cash-only days between paths.
        expected = [d.isoformat() for d in _expected(m, date.fromisoformat(min(series[0])),
                    date.fromisoformat(max(series[0])))] if series[0] else []
        gap = span != expected
        out["path_integrity_pending"] = path_pending or gap
        out["selection_integrity_pending"] = selection_pending
        if gap:
            for name in ("net", "excess", "excess_open"):
                out[name] = {"mean": None, "t": None, "t_nw": None}
            return out
    for name, s in zip(("net", "excess", "excess_open"), series):
        p = _plan_portfolio_t([s.get(d, 0.0) for d in span])
        raw_mean = p["sum"] / signal_days if signal_days and p["sum"] is not None else None
        out[name] = {"mean": round(raw_mean, 5) if raw_mean is not None else None, "raw_mean": raw_mean,
                     "t": p["t"], "t_nw": p["t_nw"]}
    return out


def verdict(s: dict) -> dict | None:
    """The registered verdict, or None before 120 complete signal days and 150 completed trades."""
    if s["signal_days"] < MIN_DAYS or s["done"] < MIN_TRADES:
        return None
    tests = [s["net"], s["excess"], s["excess_open"]]
    def finite(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    ok = all(finite(x.get("raw_mean")) and finite(x.get("t"))
             and x["raw_mean"] > 0 and x["t"] >= measure.T_PASS for x in tests)
    return {"pass": ok, **{k: s[k] for k in ("signal_days", "done", "sessions", "net", "excess", "excess_open",
                                             "win_rate", "fill_rate")}}


def build_view(log: dict, store: dict, starts: dict, now: datetime) -> dict:
    rows = {}
    for m, start in starts.items():
        s = summarise(log, store, m, start)
        frozen = store.setdefault("verdict", {}).get(COHORT[m])
        if frozen is None and not s.get("path_integrity_pending", False):
            v = verdict(s)
            if v is not None:
                frozen = store["verdict"][COHORT[m]] = {"taken": paper.hkt_str(now), **v}     # taken once
        rows[COHORT[m]] = {**s, "verdict": frozen}
    return {"min_days": MIN_DAYS, "min_trades": MIN_TRADES, "markets": rows}
