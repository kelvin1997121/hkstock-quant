"""Sanity checks on freshly downloaded prices, run before anything is computed or saved.

If Yahoo returns something broken (no index price, half the stocks missing, an impossible
index jump, or older data than what is already published), that market is skipped this run:
the page keeps its last good data and the run log carries a warning. Nothing is logged to the
live record from a skipped run.
"""
from __future__ import annotations

import math

from .data import expected_gaps


def check(prices, index: str, names: set[str], prev: dict | None, market: str | None = None) -> list[str]:
    problems = []
    c = prices.close
    if index not in c or c[index].dropna().empty:
        return [f"冇 {index} 指數價"]
    last = c[index].iloc[-1]
    if not (isinstance(last, (int, float)) and math.isfinite(last) and last > 0):
        problems.append(f"{index} 最新價唔正常:{last}")
    s = c[index].dropna()
    if len(s) >= 2:
        jump = s.iloc[-1] / s.iloc[-2] - 1
        if abs(jump) > 0.30:
            problems.append(f"{index} 單日變動 {jump * 100:+.0f}%,超出 ±30%")
    # Forward-filled prices are useful for holdings, not evidence that today's stock bar arrived.
    fresh = prices.tradable()
    have = sum(1 for t in c.columns if t in names and bool(fresh.get(t, False)))
    problems.extend(continuity_problems(prices, index, prev, market))
    if prev:
        before = sum(1 for t in prev.get("stocks", {}) if t in names)
        if before and have < 0.8 * before:
            problems.append(f"本日有效成交數據得 {have} 隻,少過上次 {before} 隻嘅八成")
        asof = c.index[-1].strftime("%Y-%m-%d")
        if prev.get("asof") and asof < prev["asof"]:
            problems.append(f"數據日期 {asof} 舊過已發佈嘅 {prev['asof']}")
    elif have < 10:
        problems.append(f"有價股票得 {have} 隻")
    return problems


def continuity_problems(prices, index: str, prev: dict | None, market: str | None = None) -> list[str]:
    c, problems = prices.close, []
    if market:
        gaps = expected_gaps(c.index[c[index].notna()], market)
        if gaps:
            problems.append('缺少指數交易日: ' + ', '.join(str(d.date()) for d in gaps[:10]))
    if prev:
        # A previously published actual trading day must not disappear inside the overlapping history.
        present = set(c.index[c[index].notna()].strftime('%Y-%m-%d'))
        first = c.index.min().strftime('%Y-%m-%d')
        last_date = c.index.max().strftime('%Y-%m-%d')
        lost = [d for d, *_ in prev.get('market', {}).get('index', []) if first <= d and d not in present]
        if prev.get('asof') and prev['asof'] > last_date and prev['asof'] not in lost:
            lost.append(prev['asof'])
        if lost:
            problems.append('已發佈指數交易日消失: ' + ', '.join(lost[:10]))
    return problems
