"""One full run: data -> features -> regime -> flows -> news -> picks -> backtest -> page data."""
from __future__ import annotations

import json
import math
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import agent, backtest, data, events, flows, indicators, levels, market_days, measure, news, quality, regime, scoring, tracking
from .universe import Market


def _num(v, nd=4):
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return v
    return None if math.isnan(v) or math.isinf(v) else round(v, nd)


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (float, np.floating, np.integer)):
        return _num(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return o


def _fundamentals(tickers: list[str]) -> dict:
    out = {}
    try:
        import yfinance as yf
        for t in tickers:
            try:
                info = yf.Ticker(t).info
                out[t] = {"pe": _num(info.get("trailingPE"), 1),
                          "yield": _num((info.get("trailingAnnualDividendYield") or 0) * 100, 2),
                          "pb": _num(info.get("priceToBook"), 2),
                          "mcap_bn": _num((info.get("marketCap") or 0) / 1e8, 0)}
            except Exception:
                pass
    except Exception as e:
        print(f"  fundamentals skipped: {e}")
    return out


def theme_table(tf: pd.DataFrame, nstats: dict) -> list[dict]:
    tf = tf.copy()
    tf["news_count"] = [nstats.get(t, {}).get("count", 0) for t in tf.index]
    tf["news_baseline"] = [nstats.get(t, {}).get("baseline", 0) for t in tf.index]
    tf["news_surge"] = [nstats.get(t, {}).get("surge", 1) for t in tf.index]
    tf["news_tone"] = [nstats.get(t, {}).get("tone", 0) for t in tf.index]
    r = lambda col: tf[col].rank(pct=True).fillna(0.5)
    tf["heat"] = (0.30 * r("rs5") + 0.25 * r("turn_ratio") + 0.20 * r("cmf5") + 0.25 * r("news_surge")) * 100
    rows = []
    for th, x in tf.sort_values("heat", ascending=False).iterrows():
        news_hot = x["news_count"] >= 3 and x["news_surge"] >= 1.5
        flow_ok = x["cmf5"] > 0 and x["rs5"] > 0
        flow_strong = x["rs5"] > 0.02 and x["turn_ratio"] > 1.2 and x["cmf5"] > 0
        if news_hot and flow_ok:
            verdict, kind = "新聞+資金共振,最值得留意", "hot"
        elif news_hot:
            verdict, kind = "新聞熱但資金冇跟,小心炒消息", "warn"
        elif flow_strong:
            verdict, kind = "資金先行,新聞未熱", "flow"
        elif x["rs5"] < -0.02 and x["cmf5"] < 0:
            verdict, kind = "資金流出,暫避", "out"
        else:
            verdict, kind = "觀望", "none"
        rows.append({"theme": th, **{k: x[k] for k in ("ret1", "ret5", "ret20", "rs5", "rs20", "turn_ratio",
                                                       "cmf5", "up_share", "turnover_bn", "news_count",
                                                       "news_baseline", "news_surge", "news_tone", "heat")},
                     **{k: int(x[k]) for k in ("up_count", "up_eligible", "observed_members", "members", "declared_members")},
                     "verdict": verdict, "kind": kind})
    return rows


def fallback_text(reg: dict, themes: list[dict], short: list[dict], long: list[dict], index_name: str) -> str:
    p = [f"【今日型勢】{reg['label']}(分數 {reg['score']:+.0f})。{reg['plan']}。"]
    top = reg["evidence"][:3]
    if top:
        p.append("主要理由:" + ";".join(e["text"] for e in top) + "。")
    if reg["against"]:
        p.append("反方證據:" + ";".join(e["text"] for e in reg["against"][:2]) + "。")
    for n in reg["notes"][:3]:
        p.append(n + "。")
    hot = [t for t in themes if t["kind"] in ("hot", "flow")][:2]
    warn = [t for t in themes if t["kind"] == "warn"][:2]
    if hot:
        p.append("【資金去向】" + ";".join(
            f"{t['theme']}({t['verdict']},5日跑贏{index_name} {t['rs5'] * 100:+.1f}%,成交 {t['turn_ratio']:.1f} 倍)" for t in hot) + "。")
    if warn:
        p.append("【提防】" + "、".join(t["theme"] for t in warn) + " 新聞多但資金未跟,追入風險高。")
    if short:
        p.append("【短炒候選】" + "、".join(f"{s['name']}({s['ticker']})" for s in short[:4]) +
                 ",參考止蝕位已列出,跌穿要走。")
    if long:
        p.append("【長揸候選】" + "、".join(f"{s['name']}({s['ticker']})" for s in long[:4]) + ",可分段收集。")
    p.append("以上只係數據分析,唔係投資建議。")
    return "\n".join(p)


def can_record_signal(session: str, asof: str, today: str, save: bool) -> bool:
    """Record only today's finished session, never an older bar or a no-save run."""
    return session == "收市後" and asof == today and save


def run(m: Market, use_news: bool = True, use_ai: bool = True, save: bool = True) -> dict:
    now = data.now_hkt()
    # Use the same exchange-local date that determined the session, even if a slow run
    # crosses midnight while loading prices/news.
    local_day = now.astimezone(ZoneInfo(m.tz)).date()
    today = local_day.isoformat()
    session = data.market_session(m, now)
    print(f"[{now:%Y-%m-%d %H:%M} HKT] {m.name} {session} - loading prices")
    prices, g = data.load(m)
    names, themes_of = m.names(), m.theme_of()
    cols = [c for c in prices.close.columns if c in names]
    asof = prices.close.index[-1].strftime("%Y-%m-%d")

    out_path = data.DOCS / m.out
    prev = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else None
    # A continuity failure must block the workflow's downstream paper/plan updates,
    # not merely return the previous snapshot with a success exit status.
    gaps = quality.continuity_problems(prices, m.index, prev, m.key)
    if session == "收市後" and asof != today:
        gaps.append(f"{m.key} completed session {today} missing: feed asof {asof}")
    if gaps:
        raise RuntimeError("; ".join(gaps))
    problems = quality.check(prices, m.index, set(names), prev, market=m.key)
    if problems:
        # keep the last good page data; GitHub shows ::warning:: lines on the run summary
        print(f"::warning::{m.name} 數據檢查唔通過,今次唔更新:" + ";".join(problems))
        if prev is None:
            raise RuntimeError("data check failed and there is no earlier data to keep")
        return prev

    f = indicators.features(prices)
    print("  regime + flows")
    sb = flows.southbound_history() if m.key == "hk" else pd.Series(dtype=float)
    x = regime.inputs(prices, f, g, sb, cols, m)
    comp = regime.components(x, m)
    rscore = regime.score(comp, m)
    # live row: use the freshest global/southbound numbers, not the "as known before that day's open" version
    live_x = x.iloc[-1].copy()
    if m.key == "hk" and not g.empty:
        for col in ("^GSPC", "^IXIC"):
            if col in g:
                live_x[col] = g[col].dropna().pct_change().iloc[-1]
        if "^VIX" in g:
            live_x["vix"] = g["^VIX"].dropna().iloc[-1]
        if "CNY=X" in g:
            s = g["CNY=X"].dropna()
            if len(s) > 6:
                live_x["cnh5"] = s.iloc[-1] / s.iloc[-6] - 1
    if len(sb):
        live_x["sb5"] = sb.iloc[-5:].sum()
    live_comp = regime.components(pd.DataFrame([live_x]), m).iloc[0]
    live_score = float(regime.score(pd.DataFrame([live_comp]), m).iloc[0])
    reg = regime.explain(live_x, live_comp, live_score, m)

    print("  scores")
    # Every date must have its own >60 genuine-bar history, as well as a
    # genuine current bar, before any cross-sectional percentile is computed.
    # The loader/display history and independent quality/coverage gates stay intact.
    eligible = prices.signal_eligible()[cols]
    short = scoring.short_score(f, cols, eligible)
    long = scoring.long_score(f, cols, eligible)

    print("  news")
    items = news.fetch(m) if use_news else []
    nstats = news.theme_stats(items, today, m, save=save) if use_news else {}
    tf = flows.theme_flows(f, prices, m)
    themes = theme_table(tf, nstats)
    heat = {t["theme"]: t["heat"] for t in themes}

    # suspended / not trading: no volume in the last 10 sessions -> never picked, flagged on the page
    suspended = {t for t in cols if prices.volume[t].iloc[-10:].sum() == 0}
    if suspended:
        print(f"  suspended / no trades: {', '.join(sorted(suspended))}")
    fresh = prices.tradable()
    stale = {t for t in prices.close.columns if not bool(fresh.get(t, False))}
    if stale.intersection(cols):
        print(f"  current bar missing/invalid: {', '.join(sorted(stale.intersection(cols)))}")
    insufficient = {t for t in cols if not bool(eligible[t].iloc[-1])} - stale
    if insufficient:
        print(f"  insufficient genuine history or invalid signal bar: {', '.join(sorted(insufficient))}")
    excluded = suspended | stale | insufficient
    last = short.iloc[-1].drop(labels=list(excluded), errors="ignore").dropna()
    final = last + 0.1 * pd.Series({t: heat.get(themes_of[t], 50) - 50 for t in last.index})
    close = prices.close.iloc[-1]
    atr = f["atr_pct"].iloc[-1]

    L = levels.frames(prices, f)

    def pick(t, sc, kind):
        c = float(close[t])
        a = float(atr[t]) if not pd.isna(atr[t]) else 0.03
        row = {"ticker": t, "name": names[t], "theme": themes_of[t], "score": sc, "close": c,
               "ret1": f["ret1"][t].iloc[-1], "ret5": f["ret5"][t].iloc[-1], "ret20": f["ret20"][t].iloc[-1],
               "rsi": f["rsi14"][t].iloc[-1], "turn_ratio": f["turn_ratio"][t].iloc[-1],
               "spark": [round(float(v), 3) for v in prices.close[t].iloc[-60:].ffill().tolist()]}
        row["plan"] = levels.plan_for(L, t, m.key)
        if kind == "short":
            row.update(short_score=float(last[t]), theme_heat=heat.get(themes_of[t]), atr_pct=a,
                       reasons=scoring.short_reasons(f, t))
        else:
            row.update(mom_12_1=f["mom_12_1"][t].iloc[-1], vol60=f["vol60"][t].iloc[-1],
                       drawdown=f["drawdown"][t].iloc[-1], reasons=scoring.long_reasons(f, t))
        return row

    short_picks = [pick(t, float(final[t]), "short") for t in final.nlargest(10).index]
    # best 6 of the tech themes by the same score, shown as cards beside the top 10
    # (display only: not logged, so the live record still covers the top 10 alone)
    tech = final[[t for t in final.index if themes_of.get(t) in m.tech_themes]]
    tech_picks = [pick(t, float(tech[t]), "short") for t in tech.nlargest(6).index]
    # strongest 2 per theme, so a weak sector still shows its best names (display only, not a forecast)
    sector_best = []
    # the sector table needs only these fields (no price chart or reasons)
    # keep the whole plan: the page shares one lookup per ticker with the short/long cards
    slim = lambda p: {k: p[k] for k in ("ticker", "name", "theme", "score", "ret5", "ret20", "plan")}
    for th in sorted(m.themes, key=lambda x: -heat.get(x, 0)):
        members = final[[t for t in final.index if themes_of.get(t) == th]]
        if len(members):
            sector_best.append({"theme": th, "heat": heat.get(th),
                                "picks": [slim(pick(t, float(members[t]), "short")) for t in members.nlargest(2).index]})
    lscore = long.iloc[-1].drop(labels=list(excluded), errors="ignore").dropna()
    long_picks = [pick(t, float(lscore[t]), "long") for t in lscore.nlargest(10).index]
    fund = _fundamentals(list(dict.fromkeys(p["ticker"] for p in long_picks + short_picks + tech_picks)))
    for p in short_picks + long_picks + tech_picks:
        p["fund"] = fund.get(p["ticker"])

    print("  backtest")
    evaluation = prices.completed_through(local_day, session)
    completed_idx = evaluation.close.index
    short_closed, long_closed = short.loc[completed_idx], long.loc[completed_idx]
    bt = backtest.run(evaluation, short_closed, long_closed, rscore.loc[completed_idx], m.index, m.cost, m.index_name)
    bt["plan"] = levels.test_short_plan(evaluation, short_closed, L)
    # the same tests with real costs and next-open entries (research/PREREG_2027-01-02_cost_benchmark_t.md)
    try:
        bt_real = measure.backtests(evaluation, short_closed, long_closed, L, m.key)
    except Exception as e:                    # an extra measurement must not stop the page
        print(f"::warning::{m.key} backtests with real costs skipped: {e!r}")
        bt_real = None

    # every stock, for the holdings check on the page
    lsc = long.iloc[-1]
    stocks = {}
    held_extra = [t for t in m.extras if t in prices.close]
    for t in cols + held_extra:
        v = lambda k: f[k][t].iloc[-1]
        stocks[t] = {"name": names.get(t) or m.extras[t], "theme": themes_of.get(t, "ETF及加密"), "close": float(close[t]),
                     "ret1": v("ret1"), "ret5": v("ret5"), "ret20": v("ret20"), "rsi": v("rsi14"),
                     "short_score": last.get(t), "long_score": None if t in stale else lsc.get(t),
                     "above_ma20": v("ma20") and close[t] > v("ma20"), "above_ma50": v("ma50") and close[t] > v("ma50"),
                     "above_ma200": None if pd.isna(v("ma200")) else bool(close[t] > v("ma200")),
                     "ma20": levels.tick_round(v("ma20"), m.key), "ma50": levels.tick_round(v("ma50"), m.key),
                     "ma200": levels.tick_round(v("ma200"), m.key), "drawdown": v("drawdown"),
                     "plan": levels.plan_for(L, t, m.key), "suspended": t in suspended, "stale": t in stale}

    cal = events.calendar(cols + held_extra, save=save)
    for t, st in stocks.items():
        e = cal.get(t, {})
        st["earnings"], st["ex_div"] = e.get("earnings"), e.get("ex_div")
        st["earnings_est"] = bool(e.get("earnings_est"))
        st["earn_days"] = events.days_until(e.get("earnings"), data.local_now(m).date())
    for p in short_picks + long_picks + tech_picks + [x for g in sector_best for x in g["picks"]]:
        p["earnings"], p["earn_days"] = stocks[p["ticker"]]["earnings"], stocks[p["ticker"]]["earn_days"]
        p["earnings_est"] = stocks[p["ticker"]]["earnings_est"]
    all_names = {**names, **m.extras}
    upcoming = events.upcoming(cal, all_names, 7, data.local_now(m).date())
    # log only on the session that produced today's bar: on a holiday the latest bar is an older day,
    # and re-logging it with newer information would flatter the live record
    if can_record_signal(session, asof, today, save):
        tracking.record(asof, reg, [p["ticker"] for p in short_picks], [p["ticker"] for p in long_picks], m.suffix,
                        universe=[t for t in cols if t not in excluded], logged_at=data.now_hkt().strftime("%Y-%m-%d %H:%M"))
    live = tracking.evaluate(evaluation, cols, m.index, m.suffix, market=m.key)
    claude_live = tracking.evaluate_claude(evaluation, cols, m.index, m.key)
    try:
        picks_daily = measure.pick_records(evaluation, m.index, m.key, m.suffix)
    except Exception as e:
        print(f"::warning::{m.key} daily pick record skipped: {e!r}")
        picks_daily = None

    ix = prices.close[m.index].iloc[-250:]
    market = {
        "key": m.key, "name": m.name, "index_name": m.index_name,
        "holidays": market_days.upcoming(m.key, local_day),
        "early_closes": market_days.upcoming_early_closes(m.key, local_day),
        "evaluation_universe": sorted(t for t in cols if t not in excluded),
        "benchmark_recovery": prices.benchmark_recovery or {},
        "evaluation_asof": completed_idx[-1].strftime("%Y-%m-%d") if len(completed_idx) else None,
        "analysis_end_hm": {"regular": market_days.analysis_end_hm(m.key),
                            "early": market_days.analysis_end_hm(m.key, early=True)},
        "index": [[d.strftime("%Y-%m-%d"), round(float(v), 1)] for d, v in ix.items()],
        "index_ma50": [None if pd.isna(v) else round(float(v), 1)
                       for v in prices.close[m.index].rolling(50).mean().iloc[-250:]],
        "indices": {k: {"name": n, "close": prices.close[k].iloc[-1],
                        "ret1": f["ret1"][k].iloc[-1], "ret5": f["ret5"][k].iloc[-1]}
                    for k, n in m.benchmarks.items() if k in prices.close},
        "global": {k: {"name": n, "close": g[k].dropna().iloc[-1],
                       "ret1": g[k].dropna().pct_change().iloc[-1],
                       "date": g[k].dropna().index[-1].strftime("%m-%d")}
                   for k, n in m.context.items() if not g.empty and k in g and g[k].notna().any()},
    }
    if m.key == "hk" and pd.Timestamp(asof).date() >= levels.HK_GRID_START:
        market["plan_grid_policy"] = levels.HK_GRID_POLICY
    sb_out = None if m.key != "hk" else {"history": [[d.strftime("%Y-%m-%d"), round(float(v), 1)] for d, v in sb.iloc[-30:].items()],
              "top": flows.southbound_top(), "sum5": _num(sb.iloc[-5:].sum(), 1) if len(sb) else None,
              "sum20": _num(sb.iloc[-20:].sum(), 1) if len(sb) else None}

    out = {"updated": now.strftime("%Y-%m-%d %H:%M"), "session": session, "asof": asof,
           "regime": reg, "market": market, "themes": themes, "southbound": sb_out,
           "short": short_picks, "long": long_picks, "tech": tech_picks, "tech_themes": list(m.tech_themes),
           "sector_best": sector_best, "stocks": stocks, "upcoming": upcoming, "claude_live": claude_live,
           "us_flow": None if m.key != "us" else {"etf": flows.etf_flows(prices, f, m), "insider": flows.insider_buys({**names, **m.extras})},
           "news": [{k: v for k, v in it.items() if k != "ts"} for it in items[:40]],  # page shows 40
           "backtest": bt, "backtest_real": bt_real, "live": live, "picks_daily": picks_daily,
           "weights": {"short": scoring.SHORT_WEIGHTS, "long": scoring.LONG_WEIGHTS, "regime": regime.WEIGHTS}}
    out = _clean(out)

    ai = None
    if use_ai:
        print("  agent")
        payload = {"market": m.name, "regime": reg, "themes": themes[:8],
                   "southbound": {"sum5": sb_out["sum5"], "top": sb_out["top"][:6]} if sb_out else None,
                   "short": [{k: p[k] for k in ("ticker", "name", "theme", "score", "close", "plan", "reasons")} for p in short_picks[:6]],
                   "long": [{k: p[k] for k in ("ticker", "name", "theme", "score", "reasons", "fund")} for p in long_picks[:6]],
                   "headlines": [it["title"] for it in items[:25]], "backtest": bt, "session": session}
        ai = agent.analyse(_clean(payload), m.name, m.suffix)
    out["analysis"] = {"text": ai["text"], "by": "Claude"} if ai else \
        {"text": fallback_text(reg, themes, short_picks, long_picks, m.index_name), "by": "系統規則"}

    if save:
        data.DOCS.mkdir(parents=True, exist_ok=True)
        (data.DOCS / m.out).write_text(json.dumps(out, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")
        print(f"  wrote {data.DOCS / m.out}")
    return out
