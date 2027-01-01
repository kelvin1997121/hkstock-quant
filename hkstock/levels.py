"""Buy zone, stop-loss and targets for every stock, from support/resistance and ATR.

Rules fixed 2026-11-09, before any test of them (see test_short_plan):

Short trade (1-2 weeks), a = 14-day ATR in price terms:
  entry high = close, or close - 0.5a if RSI >= 70 (don't chase a hot stock)
  entry low  = the highest support (MA20, 10-day low) between close - 2a and entry high - 0.2a;
               if none, entry high - a
  stop       = entry low - a
  target 1   = nearest resistance (20/60/250-day high) at least close + a, else close + 2a
  target 2   = next resistance at least target 1 + a, else target 1 + 1.5a

Long hold (3-12 months):
  zone high  = min(close, MA50 + 0.5a)
  zone low   = max(min(MA200, zone high - a), zone high - 3a)
  stop       = min(zone low - 1.5a, MA200 x 0.97)
  target     = max(52-week high, close x 1.15)

Prices are rounded to the exchange tick (HK spread table; US 0.01).
"""
from __future__ import annotations

import math
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_EVEN

import numpy as np
import pandas as pd

HK_TICKS = [(0.25, 0.001), (0.5, 0.005), (10, 0.01), (20, 0.02), (100, 0.05), (200, 0.1),
            (500, 0.2), (1000, 0.5), (2000, 1), (5000, 2), (math.inf, 5)]

# New *hypothetical order levels* only, never raw/adjusted bars or moving averages.
# HKEX code 01, full spread table in Phase 2 FAQ pp. 2-3:
# https://www.hkex.com.hk/-/media/HKEX-Market/Services/Circulars-and-Notices/Participant-and-Members-Circulars/SEHK/2026/ReductionofMinimumSpreadsFAQP2_E.pdf
# Phase 1 launched 2025-08-04, Phase 2 launched 2026-08-03.
HKEX_PHASE1 = date(2025, 8, 4)
HKEX_PHASE2 = date(2026, 8, 3)
HK_GRID_START = date(2027, 1, 4)
HK_GRID_POLICY = "hkex-table01-v1"
# Explicit reviewed HKD equity/REIT universe from HKEX Full List of Securities,
# labeled 2027-01-04 (retrieved 2027-01-01; prospective classification only).
# All 80 below have table code 1. New additions must be reviewed; .HK is not proof
# (e.g. 3033.HK is an ETP / table 5). Source URL: HKEX ListOfSecurities.xlsx.
HK_GRID_CODES = frozenset(
    "0001 0002 0003 0005 0006 0012 0016 0020 0175 0285 0291 0316 0358 0386 0388 "
    "0669 0688 0700 0728 0762 0817 0823 0857 0883 0939 0941 0960 0981 0992 "
    "1024 1088 1093 1109 1113 1171 1177 1208 1211 1299 1347 1398 1801 1810 1818 "
    "1919 1929 2015 2020 2202 2252 2269 2318 2331 2333 2359 2382 2388 2600 2618 "
    "2628 2888 2899 3690 3988 3993 6160 6181 6682 6862 9618 9633 9866 9868 "
    "9880 9888 9926 9961 9988 9992 9999".split())
HK_GRID_TICKERS = frozenset(code + ".HK" for code in HK_GRID_CODES)


def _table01(day: date):
    # Upper endpoint is inclusive; prices are exact decimal exchange values.
    low = [("0.25", ".001"), ("10", ".005")] if day >= HKEX_PHASE2 else [
        ("0.25", ".001"), ("0.50", ".005"), ("10", ".01")]
    middle = [("20", ".01"), ("50", ".02"), ("100", ".05")] if day >= HKEX_PHASE1 else [
        ("20", ".02"), ("100", ".05")]
    upper = [("200", ".1"), ("500", ".2"), ("1000", ".5"), ("2000", "1"),
             ("5000", "2"), ("9995", "5")]
    return [(Decimal(lim), Decimal(step)) for lim, step in low + middle + upper]


def _grid_decimal(p):
    if isinstance(p, (bool, np.bool_)):
        return None
    try:
        x = Decimal(str(p))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return x if x.is_finite() and Decimal(".01") <= x <= Decimal("9995") else None


def table01_price(p, day: date, ticker: str, mode: str = "nearest") -> float | None:
    """Round a hypothetical order reference on table 01 for a reviewed ticker/date.

    Never classify by suffix alone. Invalid prices below HKEX minimum or above
    maximum are not clamped. Round down for buy/stop, nearest-even for target as
    in the old policy; the full plan is checked for ordering after rounding.
    Historical day controls table rules only, not a claim of historical instrument
    membership from the prospective whitelist.
    """
    if ticker not in HK_GRID_TICKERS or mode not in ("nearest", "down"):
        return None
    x = _grid_decimal(p)
    if x is None:
        return None
    step = next(sp for lim, sp in _table01(day) if x <= lim)
    v = (x / step).to_integral_value(rounding=ROUND_FLOOR if mode == "down" else ROUND_HALF_EVEN) * step
    return float(v)


def valid_table01(p, day: date, ticker: str) -> bool:
    x = _grid_decimal(p)
    if ticker not in HK_GRID_TICKERS or x is None:
        return False
    step = next(sp for lim, sp in _table01(day) if x <= lim)
    return x % step == 0


def _ordered_short(s: dict) -> bool:
    try:
        return 0 < s["stop"] < s["entry_low"] <= s["entry_high"] < s["t1"] < s["t2"]
    except (ValueError, TypeError, KeyError):
        return False


def _ordered_long(s: dict) -> bool:
    try:
        return 0 < s["stop"] < s["zone_low"] <= s["zone_high"] < s["target"]
    except (ValueError, TypeError, KeyError):
        return False


def verified_short(s: dict, day: date, ticker: str) -> bool:
    return (all(valid_table01(s.get(k), day, ticker)
                for k in ("stop", "entry_low", "entry_high", "t1", "t2"))
            and _ordered_short(s))


def tick_round(p: float, market: str, mode: str = "nearest") -> float | None:
    """Round to a valid price step. Buy levels and stops round down (never above the price
    they came from); targets and display values round to nearest."""
    if p is None or not np.isfinite(p) or p <= 0:
        return None
    step = 0.01 if market == "us" else next(s for lim, s in HK_TICKS if p < lim)
    q = p / step
    q = math.floor(q + 1e-9) if mode == "down" else round(q)
    return round(q * step, 3)


def frames(prices, f: dict) -> dict[str, pd.DataFrame]:
    """All plan levels as date x ticker frames (causal: day t uses data to t)."""
    c, a = prices.close, f["atr_pct"] * prices.close
    rsi = f["rsi14"]
    low10 = prices.low.rolling(10, min_periods=10).min()
    hi = {n: prices.high.rolling(n, min_periods=min(n, 120)).max() for n in (20, 60, 250)}

    eh = c.where(rsi < 70, c - 0.5 * a)
    el = pd.DataFrame(np.nan, index=c.index, columns=c.columns)
    for sup in (f["ma20"], low10):
        ok = (sup <= eh - 0.2 * a) & (sup >= c - 2 * a)
        el = el.where(~ok | (el >= sup), sup.where(ok))
    el = el.fillna(eh - a)
    stop = el - a

    t1 = pd.DataFrame(np.inf, index=c.index, columns=c.columns)
    for r in hi.values():
        ok = r >= c + a
        t1 = t1.where(~ok | (t1 <= r), r)
    t1 = t1.where(np.isfinite(t1), c + 2 * a)
    t2 = pd.DataFrame(np.inf, index=c.index, columns=c.columns)
    for r in hi.values():
        ok = r >= t1 + a
        t2 = t2.where(~ok | (t2 <= r), r)
    t2 = t2.where(np.isfinite(t2), t1 + 1.5 * a)

    zh = np.minimum(c, f["ma50"] + 0.5 * a)
    zl = np.maximum(np.minimum(f["ma200"], zh - a), zh - 3 * a)
    lstop = np.minimum(zl - 1.5 * a, f["ma200"] * 0.97)
    ltarget = np.maximum(hi[250], c * 1.15)
    return {"entry_low": el, "entry_high": eh, "stop": stop, "t1": t1, "t2": t2, "atr": a,
            "support": low10, "res20": hi[20], "res250": hi[250],
            "zone_low": zl, "zone_high": zh, "long_stop": lstop, "long_target": ltarget}


def plan_for(L: dict, t: str, market: str, i: int = -1) -> dict:
    g = lambda k: float(L[k][t].iloc[i]) if not pd.isna(L[k][t].iloc[i]) else None
    r = lambda k, mode="nearest": tick_round(g(k), market, mode)
    el, eh, st, t1 = g("entry_low"), g("entry_high"), g("stop"), g("t1")
    mid = (el + eh) / 2 if el and eh else None
    rr = (t1 - mid) / (mid - st) if mid and st and t1 and mid > st else None
    out = {
        "short": {"entry_low": r("entry_low", "down"), "entry_high": r("entry_high", "down"), "stop": r("stop", "down"),
                  "t1": r("t1"), "t2": r("t2"), "rr": round(rr, 2) if rr else None,
                  "stop_pct": round((st / mid - 1) * 100, 1) if mid and st else None,
                  "t1_pct": round((t1 / mid - 1) * 100, 1) if mid and t1 else None},
        "long": {"zone_low": r("zone_low", "down"), "zone_high": r("zone_high", "down"), "stop": r("long_stop", "down"),
                 "target": r("long_target")},
        "support": r("support", "down"), "resistance": r("res20"), "high52": r("res250"),
    }

    # The new price policy is prospective, and is applied to the actual plan
    # frame row date, never to an intraday clock or to earlier frozen records.
    # US, other products and earlier rows retain legacy numeric behavior.
    if market != "hk":
        return out
    day = pd.Timestamp(L["entry_high"][t].index[i]).date()
    if day < HK_GRID_START:
        return out
    out["price_grid"] = {"policy": HK_GRID_POLICY, "asof": day.isoformat(),
                         "instrument": "table01" if t in HK_GRID_TICKERS else "unverified"}
    if t not in HK_GRID_TICKERS:
        # Keep existing numeric references for excluded/unreviewed products,
        # but do not present these as exchange-grid verified or admit a trade.
        out["short"]["grid_status"] = out["long"]["grid_status"] = "unclassified"
        return out
    r = lambda k, mode="nearest": table01_price(g(k), day, t, mode)
    sh = {"entry_low": r("entry_low", "down"), "entry_high": r("entry_high", "down"),
          "stop": r("stop", "down"), "t1": r("t1"), "t2": r("t2")}
    lo = {"zone_low": r("zone_low", "down"), "zone_high": r("zone_high", "down"),
          "stop": r("long_stop", "down"), "target": r("long_target")}
    good = verified_short(sh, day, t)
    if good:
        # Recompute only published plan diagnostics from the executable rounded
        # references. Positions, indicators and historical backtests are unchanged.
        el, eh, st, t1 = (sh[k] for k in ("entry_low", "entry_high", "stop", "t1"))
        mid = (el + eh) / 2
        sh.update(rr=round((t1 - mid) / (mid - st), 2),
                  stop_pct=round((st / mid - 1) * 100, 1), t1_pct=round((t1 / mid - 1) * 100, 1),
                  grid_status="verified")
    else:
        # Do not silently invent levels or push them apart if rounding collapses
        # the risk zone. No new simulated order for this candidate.
        sh = {k: None for k in ("entry_low", "entry_high", "stop", "t1", "t2", "rr", "stop_pct", "t1_pct")}
        sh["grid_status"] = "invalid"
    if all(valid_table01(v, day, t) for v in lo.values()) and _ordered_long(lo):
        lo["grid_status"] = "verified"
    else:
        lo = {k: None for k in lo}
        lo["grid_status"] = "invalid"
    out.update(short=sh, long=lo, support=r("support", "down"), resistance=r("res20"), high52=r("res250"))
    return out


def test_short_plan(prices, short_score: pd.DataFrame, L: dict, days: int = 10, top: int = 10) -> dict | None:
    """Every 5th day buy the top-10 short picks at the close, then walk forward up to `days` days:
    target 1 first = +R (reward/risk), stop first = -1R (both in one day counts as stop),
    neither = the move at day `days` in R. Trades on one date move together, so t is taken over
    per-date average R and divided by sqrt(days / 5) for the overlapping holds.
    PASS if mean R > 0 with that t >= 2 (rule fixed 2026-11-09)."""
    c, hi, lo = prices.close, prices.high, prices.low
    observed = prices.valid_bars()
    res, missing, missing_dates = [], 0, 0
    dates = short_score.index[:-days][::5]
    pos = {d: k for k, d in enumerate(c.index)}
    for d in dates:
        s = short_score.loc[d].where(observed.loc[d]).dropna()
        if len(s) < 20:
            continue
        k = pos[d]
        day_results = []
        day_missing = False
        for t in s.nlargest(top).index:
            e, st, tg = c[t].iloc[k], L["stop"][t].iloc[k], L["t1"][t].iloc[k]
            if not (np.isfinite(e) and np.isfinite(st) and np.isfinite(tg)) or e <= st or tg <= e:
                continue
            risk = e - st
            out = None
            for j in range(k + 1, k + days + 1):
                if not observed[t].iloc[j]:
                    missing += 1
                    day_missing = True
                    break  # no way to know if an exit was reached on a missing bar
                if lo[t].iloc[j] <= st:
                    out = ("stop", -1.0)
                    break
                if hi[t].iloc[j] >= tg:
                    out = ("target", (tg - e) / risk)
                    break
            else:
                out = ("open", (c[t].iloc[k + days] - e) / risk)
            if out is not None:
                day_results.append((d, *out))
        if day_missing:
            missing_dates += 1  # preserve the selected portfolio, not just the survivors
        else:
            res.extend(day_results)
    if len(res) < 50:
        return None
    rs = np.array([x[2] for x in res])
    kinds = [x[1] for x in res]
    per_date = pd.Series(rs, index=[x[0] for x in res]).groupby(level=0).mean()
    se = per_date.std(ddof=1) / np.sqrt(len(per_date))
    t = per_date.mean() / se / np.sqrt(days / 5) if np.isfinite(se) and se > 0 else None
    return {"n": len(rs), "missing_trades": missing, "missing_dates": missing_dates, "target_first": round(kinds.count("target") / len(rs) * 100, 1),
            "stop_first": round(kinds.count("stop") / len(rs) * 100, 1),
            "neither": round(kinds.count("open") / len(rs) * 100, 1),
            "mean_r": round(float(rs.mean()), 3), "t": round(float(t), 2) if t is not None else None,
            "pass": bool(t is not None and t >= 2 and rs.mean() > 0),
            "rule": f"每5日買短炒頭{top}隻(收市價),{days}日內先到目標1定先到止蝕;平均R > 0 且 t ≥ 2 先算合格"}
