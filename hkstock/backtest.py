"""Honest check of the fixed rules on past data.

Pass rules, written 2026-11-09 BEFORE the first run and not to be changed after
seeing results:
  * Short score: every 5th trading day (non-overlapping), Spearman IC between the
    score and the next 5-day return. PASS if mean IC t-stat >= 2.0 AND the top 10
    beat the universe average AFTER round-trip cost (HK 0.3%; US 0.1%, set
    2026-11-09 before the first US run).
  * Long score: every 20th day, next 60-day return; t-stat divided by sqrt(3) for the
    overlap. PASS if adjusted t >= 2.0 AND top 10 beat the universe average.
  * Regime: every 5th day, correlation of score with the next 5-day index return.
    PASS if t-stat >= 2.0.

Known biases, stated on the page: the universe is today's names (survivorship bias
flatters long-only results), and news/southbound-by-theme have no history so the
theme heat overlay is not tested here. The live log (tracking.py) is the real test.
"""
from __future__ import annotations

import numpy as np
import pandas as pd



def _ic_test(score: pd.DataFrame, fwd: pd.DataFrame, step: int, overlap: float = 1.0, top: int = 10):
    dates = score.index[::step]
    ics, ex, hits, used = [], [], [], []
    missing, undefined = 0, 0
    for d in dates:
        s = score.loc[d]
        # Rank only with information known at the signal date. Never use future
        # outcomes to choose a survivor instead of an originally selected stock.
        s = s[np.isfinite(s)]
        if len(s) < 20:
            continue
        picks = s.nlargest(top).index
        r = fwd.loc[d].reindex(s.index)
        # No imputed return or incomplete benchmark basket counts as a true outcome.
        if not np.isfinite(r).all():
            missing += 1
            continue
        ic = s.rank().corr(r.rank())
        if not np.isfinite(ic):
            undefined += 1
            continue
        ics.append(ic)
        topn = r[picks].mean()
        ex.append(topn - r.mean())
        hits.append(topn > r.mean())
        used.append(d)
    if not used:
        return {"n": 0, "ic": None, "t": None, "top_excess": None, "hit": None,
                "start": None, "end": None, "missing_dates": missing, "undefined_dates": undefined}
    ics, ex = np.array(ics), np.array(ex)
    se = ics.std(ddof=1) / np.sqrt(len(ics)) if len(ics) >= 10 else np.nan
    t = ics.mean() / se / np.sqrt(overlap) if np.isfinite(se) and se > 0 else None
    return {"n": len(ics), "ic": round(float(ics.mean()), 3), "t": float(t) if t is not None else None,
            "top_excess": float(ex.mean()) * 100, "hit": round(float(np.mean(hits)) * 100, 1),
            "start": str(used[0].date()), "end": str(used[-1].date()),
            "missing_dates": missing, "undefined_dates": undefined}


def run(prices, short: pd.DataFrame, long: pd.DataFrame, regime_score: pd.Series, index: str = "^HSI",
        cost: float = 0.003, index_name: str = "恒指") -> dict:
    observed = prices.valid_bars()[short.columns]
    c = prices.close[short.columns].where(observed)
    fwd5 = c.shift(-5) / c - 1
    fwd60 = c.shift(-60) / c - 1
    out = {}

    r = _ic_test(short.where(observed).iloc[:-5], fwd5, step=5)
    if r:
        net = r["top_excess"] - cost * 100 if r["top_excess"] is not None else None
        r["pass"] = bool(r["t"] is not None and r["t"] >= 2.0 and net is not None and net > 0)
        r["top_excess_net"] = round(net, 2) if net is not None else None
        r["top_excess"] = round(r["top_excess"], 2) if r["top_excess"] is not None else None
        r["t"] = round(r["t"], 2) if r["t"] is not None else None
        r["rule"] = f"每5日揀分數最高10隻,持5日;IC t值 ≥ 2 及扣{cost * 100:.1f}%成本後跑贏平均先算合格"
    out["short"] = r

    r = _ic_test(long.where(observed).iloc[:-60], fwd60, step=20, overlap=3)
    if r:
        r["pass"] = bool(r["t"] is not None and r["t"] >= 2.0 and r["top_excess"] is not None and r["top_excess"] > 0)
        r["top_excess"] = round(r["top_excess"], 2) if r["top_excess"] is not None else None
        r["t"] = round(r["t"], 2) if r["t"] is not None else None
        r["rule"] = "每20日揀分數最高10隻,持60日;重疊調整後 t ≥ 2 及跑贏平均先算合格"
    out["long"] = r

    hsi = prices.close[index]
    f5 = (hsi.shift(-5) / hsi - 1)
    df = pd.DataFrame({"s": regime_score, "r": f5}).dropna().iloc[::5]
    if len(df) > 30:
        corr = df["s"].corr(df["r"])
        t = corr * np.sqrt((len(df) - 2) / max(1 - corr ** 2, 1e-9)) if np.isfinite(corr) else None
        bull = df.loc[df["s"] >= 15, "r"]
        bear = df.loc[df["s"] <= -15, "r"]
        out["regime"] = {"n": len(df), "corr": round(float(corr), 3) if np.isfinite(corr) else None, "t": round(float(t), 2) if t is not None else None,
                         "bull_n": int(len(bull)), "bull_ret": round(float(bull.mean() * 100), 2) if len(bull) else None,
                         "bear_n": int(len(bear)), "bear_ret": round(float(bear.mean() * 100), 2) if len(bear) else None,
                         "all_ret": round(float(df["r"].mean() * 100), 2),
                         "start": str(df.index[0].date()), "end": str(df.index[-1].date()),
                         "pass": bool(t is not None and t >= 2.0),
                         "rule": f"型勢分數同之後5日{index_name}回報嘅相關;t ≥ 2 先算合格"}
    return out
