"""估值: how much profit growth each stock's price already asks for.

A reverse discounted-profit model, the same for every company:
  - profit over the next 12 months comes from analysts' forecasts: this and next fiscal year, weighted by
    how much of this year is left, converted to the currency the stock trades in;
  - it then grows at one rate for 10 years, and part of it goes back to shareholders: 60% in the US
    (dividends and buybacks), 40% in Hong Kong (mostly dividends; the pool's median was 35% in 2026-12);
  - after 10 years the stock sells at 16.4 times forward profit, the S&P 500's 25-year average (FactSet,
    2026-11-05), or at the median of its own sector today where that is lower;
  - the buyer wants 10% a year, about what the S&P 500 has returned over the long run.
The page turns it round: the growth that makes today's price come out is the growth the price asks for. At
the market's average multiple that is about 6% a year. Of the world's 5,000 largest listed companies, one
in eight grew its sales by more than 10% a year over a decade (McKinsey, The ten rules of growth).

It is a yardstick, not a forecast. It says nothing about the next weeks, it cannot be backtested here (Yahoo
keeps no old forecasts), and nothing in it feeds the scores, the candidate lists or the simulated account.
Where there is a loss, no forecast, or figures that do not fit together, the page says it cannot tell.

docs/valuation.json is written by GitHub Actions only. Yahoo is asked about BATCH stocks per run until the
whole pool has been refreshed that day.
"""
from __future__ import annotations

import json
import math
import statistics
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone

from .data import DOCS, now_hkt
from .universe import MARKETS

VIEW = DOCS / "valuation.json"
RETURN, YEARS = 0.10, 10
PAYOUT = {"hk": 0.40, "us": 0.60}
MARKET_PE, LOWEST_PE = 16.4, 5.0
LEVELS = [[3, "平"], [9, "合理"], [16, "貴"], [None, "極貴"]]      # growth asked for, % a year, up to
BATCH, THREADS = 60, 4
# profit swings with prices or demand here, so the P/E is lowest just before profit falls
CYCLICAL = {"AI晶片", "半導體設備", "AI及半導體", "能源", "石油煤炭", "黃金礦業", "黃金及有色", "航運物流", "內房"}


def curve() -> list[list[float]]:
    """[growth %, paid, sold] for -30% to 60%: a share is worth eps * (payout * paid + sold * resale P/E)."""
    rows = []
    for g in range(-30, 61):
        q = (1 + g / 100) / (1 + RETURN)
        rows.append([g, round(sum(q ** t for t in range(YEARS)) / (1 + RETURN), 4), round(q ** YEARS, 5)])
    return rows


def growth_asked(pe: float, resale_pe: float, payout: float) -> float:
    """Yearly growth, in %, at which a share on this forward P/E returns 10% a year. The page does the same."""
    rows = [(g, payout * paid + sold * resale_pe) for g, paid, sold in curve()]
    for (g0, v0), (_, v1) in zip(rows, rows[1:]):
        if v0 <= pe <= v1:
            return g0 + (pe - v0) / (v1 - v0)
    return rows[0][0] if pe < rows[0][1] else rows[-1][0]


def next_12_months(this_year: float, next_year: float, year_end: date, today: date) -> float:
    left = min(1.0, max(0.0, (year_end - today).days / 365))
    return this_year * left + next_year * (1 - left)


def _num(v) -> float | None:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _year_end(tk, info: dict) -> str | None:
    """Last day of the fiscal year that the "0y" forecast is for."""
    try:       # Yahoo dates each forecast; yfinance downloads that but has no public name for it
        end = next(x["endDate"] for x in tk._analysis._fetch_earnings_trend()["trend"] if x["period"] == "0y")
        return date.fromisoformat(end).isoformat()
    except Exception:
        end = _num(info.get("nextFiscalYearEnd"))
        return datetime.fromtimestamp(end, timezone.utc).date().isoformat() if end else None


def _fetch(ticker: str) -> dict:
    """Price, analysts' profit forecasts for this and next fiscal year, and their average price target."""
    import yfinance as yf
    tk = yf.Ticker(ticker)
    i, e = tk.info, tk.earnings_estimate
    col = lambda k: {p: e.at[p, k] for p in ("0y", "+1y") if e is not None and k in e and p in e.index}
    avg, n, ccy = col("avg"), col("numberOfAnalysts"), col("currency")
    return {"price": _num(i.get("currentPrice") or i.get("regularMarketPrice")), "ccy": i.get("currency"),
            "eps0": _num(avg.get("0y")), "eps1": _num(avg.get("+1y")), "eps_ccy": ccy.get("0y"),
            "n": int(_num(n.get("+1y")) or 0), "year_end": _year_end(tk, i),
            "pe_past": _num(i.get("trailingPE")), "target": _num(i.get("targetMeanPrice")),
            "target_n": int(_num(i.get("numberOfAnalystOpinions")) or 0)}


def _rates(currencies: set[str]) -> dict[str, float]:
    """Units of each currency per US dollar."""
    import yfinance as yf
    out, ask = {"USD": 1.0}, sorted(currencies - {"USD"})
    if ask:
        close = yf.download([f"{c}=X" for c in ask], period="5d", progress=False)["Close"].ffill()
        out |= {c: float(close[f"{c}=X"].iloc[-1]) for c in ask if f"{c}=X" in close}
    return {c: v for c, v in out.items() if v > 0}


def row(raw: dict, rates: dict[str, float], today: date) -> dict:
    """One stock as the page needs it. `why` is set when growth cannot be worked out."""
    out = {"day": today.isoformat(), "ccy": raw["ccy"], "eps_ccy": raw["eps_ccy"], "n": raw["n"],
           "target": raw["target"], "target_n": raw["target_n"]}
    e0, e1, end = raw["eps0"], raw["eps1"], raw["year_end"]
    if None in (raw["price"], raw["ccy"], raw["eps_ccy"], e0, e1, end):
        return out | {"why": "none"}
    eps = next_12_months(e0, e1, date.fromisoformat(end), today) * rates[raw["ccy"]] / rates[raw["eps_ccy"]]
    if eps <= 0:
        return out | {"why": "loss"}
    pe = raw["price"] / eps
    out |= {"eps": round(eps, 4), "pe": round(pe, 1), "up": round(e1 / e0 - 1, 3) if e0 > 0 else None}
    # a wrong currency or share ratio shows up as a forward P/E next to zero or far above the past one
    if pe < 2 or (raw["pe_past"] or 0) > 0 and pe > 2.5 * raw["pe_past"]:
        out["why"] = "odd"
    return out


def resale(rows: dict[str, dict]) -> dict[str, float]:
    """{ticker: P/E it sells at after 10 years}: its sector's median today, at most the market's average."""
    out = {}
    for m in MARKETS.values():
        good = {t: rows[t]["pe"] for t in m.names() if "pe" in rows.get(t, {}) and "why" not in rows[t]}
        if not good:
            continue
        whole = statistics.median(good.values())
        for names in m.themes.values():
            pes = [good[t] for t in names if t in good]
            mid = statistics.median(pes) if len(pes) >= 3 else whole
            out |= {t: round(min(MARKET_PE, max(LOWEST_PE, mid)), 1) for t in names if t in good}
    return out


def update(now: datetime | None = None, fetch=_fetch, rates=_rates) -> int:
    """Refresh the stocks not yet refreshed today, BATCH at a time. Returns how many were."""
    now = now or now_hkt()
    today = now.date()
    old = json.loads(VIEW.read_text(encoding="utf-8")) if VIEW.exists() else {}
    themes = {t: th for m in MARKETS.values() for t, th in m.theme_of().items()}
    rows = {t: r for t, r in old.get("stocks", {}).items() if t in themes}
    due = sorted((t for t in themes if rows.get(t, {}).get("day", "") < today.isoformat()),
                 key=lambda t: rows.get(t, {}).get("day", ""))[:BATCH]
    if not due:
        return 0

    def ask(t):
        try:
            return t, fetch(t)
        except Exception as e:
            return t, e
    with ThreadPoolExecutor(THREADS) as pool:
        got = dict(pool.map(ask, due))
    raw = {t: r for t, r in got.items() if isinstance(r, dict)}
    money = lambda r: {r["ccy"], r["eps_ccy"]} - {None}
    fx = rates(set().union(*map(money, raw.values()))) if raw else {}
    raw = {t: r for t, r in raw.items() if money(r) <= fx.keys()}
    if len(raw) * 2 < len(due):            # Yahoo is refusing: keep what is there and ask again next run
        first = next((str(r) for r in got.values() if not isinstance(r, dict)), "no exchange rates")
        raise RuntimeError(f"no answer for {len(due) - len(raw)} of {len(due)} stocks, e.g. {first}")
    for t in due:                          # one that fails alone keeps its old figures until tomorrow
        rows[t] = row(raw[t], fx, today) if t in raw else rows.get(t, {"why": "none"}) | {"day": today.isoformat()}
    exits = resale(rows)
    for t, r in rows.items():
        r["theme"] = themes[t]
        r.pop("exit", None)
        if t in exits:
            r["exit"] = exits[t]
    VIEW.write_text(json.dumps({"updated": now.strftime("%Y-%m-%d %H:%M"), "levels": LEVELS, "payout": PAYOUT,
                                "market_pe": MARKET_PE, "cyclical": sorted(CYCLICAL), "curve": curve(),
                                "stocks": dict(sorted(rows.items()))},
                               ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"  valuation: {len(raw)} of {len(due)} refreshed")
    return len(raw)
