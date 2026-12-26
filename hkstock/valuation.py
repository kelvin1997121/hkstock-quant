"""估值: how much profit growth each stock's price already asks for.

A reverse discounted-profit model, the same for every company:
  - profit over the next 12 months comes from analysts' forecasts for this and next fiscal year, weighted by
    how much of this year is left and converted to the currency the stock trades in. Both years are on the
    basis most of that company's analysts use, before or after one-off items;
  - it then grows at one rate for 10 years, and part of it goes back to shareholders: 60% in the US
    (dividends and buybacks), 40% in Hong Kong (mostly dividends; the pool's median was 35% in 2026-12);
  - after 10 years the stock sells at today's own multiple of forward profit, but at most at 16.4 times, the
    S&P 500's 25-year average (FactSet, 2026-11-05): cheap ones are not assumed to become dearer, dear ones
    are assumed to come back to the average. The sector's median was tried and dropped: it priced AIA and HKEX
    like the mainland banks they share a sector with here;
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
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone

from .data import DOCS, now_hkt
from .universe import MARKETS

VIEW = DOCS / "valuation.json"
RETURN, YEARS = 0.10, 10
PAYOUT = {"hk": 0.40, "us": 0.60}
MARKET_PE = 16.4
LEVELS = [[3, "平"], [9, "合理"], [16, "貴"], [None, "極貴"]]      # growth asked for, % a year, up to
BATCH, THREADS = 60, 4
VERSION = 4               # raise it when what is stored per stock changes: every stock is then refreshed
# profit swings with prices or demand here, so the P/E is lowest just before profit falls
CYCLICAL = {"AI晶片", "半導體設備", "AI及半導體", "能源", "石油煤炭", "黃金礦業", "黃金及有色", "內房",
            "1919.HK", "0316.HK"}      # the two shipping lines; JD Logistics in the same sector delivers parcels
# profit is mostly the rise and fall of the bitcoin it holds, so a multiple of it says nothing
PAPER_PROFIT = {"MSTR"}


def curve() -> list[list[float]]:
    """[growth %, paid, sold] for -30% to 60%: a share is worth eps * (payout * paid + sold * resale P/E)."""
    rows = []
    for g in range(-30, 61):
        q = (1 + g / 100) / (1 + RETURN)
        rows.append([g, round(sum(q ** t for t in range(YEARS)) / (1 + RETURN), 4), round(q ** YEARS, 5)])
    return rows


def growth_asked(pe: float, payout: float) -> float:
    """Yearly growth, in %, at which a share on this forward P/E returns 10% a year. The page does the same."""
    rows = [(g, payout * paid + sold * min(pe, MARKET_PE)) for g, paid, sold in curve()]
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


def _both_years(tk, basis: str | None) -> dict | None:
    """Analysts' average profit per share for this and next fiscal year on one basis; None unless it has both."""
    e = tk.get_earnings_estimate(methodology=basis)
    if e is None or not {"avg", "numberOfAnalysts", "currency"} <= set(e) or not {"0y", "+1y"} <= set(e.index):
        return None
    e0, e1 = (_num(e.at[p, "avg"]) for p in ("0y", "+1y"))
    return None if None in (e0, e1) else {"eps0": e0, "eps1": e1, "eps_ccy": e.at["0y", "currency"], "basis": basis,
                                          "n": int(_num(e.at["+1y", "numberOfAnalysts"]) or 0)}


def _forecast(tk) -> dict:
    """The forecast most analysts follow, before ("normalized") or after ("gaap") one-off items, and next year's
    growth before them where known: Alphabet's profit after them swings with the companies it has invested in.
    Yahoo's usual table comes last, as it can switch basis between the two years: Palo Alto's profit halves there."""
    plain, gaap = _both_years(tk, "normalized"), _both_years(tk, "gaap")
    best = max((f for f in (plain, gaap) if f), key=lambda f: f["n"], default=None) or _both_years(tk, None)
    if not best:
        return dict.fromkeys(("eps0", "eps1", "eps_ccy", "basis", "up")) | {"n": 0}
    e0, e1 = ((plain or best)[k] for k in ("eps0", "eps1"))
    return best | {"up": round(e1 / e0 - 1, 3) if e0 > 0 else None}


def _year_end(tk, basis: str | None, info: dict) -> str | None:
    """Last day of the fiscal year that the "0y" forecast is for."""
    try:       # Yahoo dates each forecast; yfinance downloads that but has no public name for it
        end = next(x["endDate"] for x in tk._analysis._fetch_earnings_trend(basis)["trend"] if x["period"] == "0y")
        return date.fromisoformat(end).isoformat()
    except Exception:
        end = _num(info.get("nextFiscalYearEnd"))
        return datetime.fromtimestamp(end, timezone.utc).date().isoformat() if end else None


def _fetch(ticker: str) -> dict:
    """Price, analysts' profit forecasts for this and next fiscal year, and their average price target."""
    import yfinance as yf
    tk = yf.Ticker(ticker)
    i, f = tk.info, _forecast(tk)
    return f | {"price": _num(i.get("currentPrice") or i.get("regularMarketPrice")), "ccy": i.get("currency"),
                "year_end": _year_end(tk, f["basis"], i), "pe_past": _num(i.get("trailingPE")),
                "target": _num(i.get("targetMeanPrice")), "target_n": int(_num(i.get("numberOfAnalystOpinions")) or 0)}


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
    out = {"day": today.isoformat(), "v": VERSION, "ccy": raw["ccy"], "eps_ccy": raw["eps_ccy"], "n": raw["n"],
           "basis": raw["basis"], "target": raw["target"], "target_n": raw["target_n"]}
    e0, e1, end = raw["eps0"], raw["eps1"], raw["year_end"]
    if None in (raw["price"], raw["ccy"], raw["eps_ccy"], e0, e1, end):
        return out | {"why": "none"}
    eps = next_12_months(e0, e1, date.fromisoformat(end), today) * rates[raw["ccy"]] / rates[raw["eps_ccy"]]
    if eps <= 0:
        return out | {"why": "loss"}
    pe = raw["price"] / eps
    out |= {"eps": round(eps, 4), "pe": round(pe, 1), "up": raw["up"]}
    # next to zero: a wrong currency or share ratio; far above the past one: the same, or a past year swollen
    # by a one-off gain
    if pe < 2 or (raw["pe_past"] or 0) > 0 and pe > 2.5 * raw["pe_past"]:
        out["why"] = "odd"
    return out


def update(now: datetime | None = None, fetch=_fetch, rates=_rates) -> int:
    """Refresh the stocks not yet refreshed today, BATCH at a time. Returns how many were."""
    now = now or now_hkt()
    today = now.date()
    old = json.loads(VIEW.read_text(encoding="utf-8")) if VIEW.exists() else {}
    themes = {t: th for m in MARKETS.values() for t, th in m.theme_of().items()}
    rows = {t: r for t, r in old.get("stocks", {}).items() if t in themes}
    fresh = lambda r: r.get("v") == VERSION and r["day"] >= today.isoformat()
    due = sorted((t for t in themes if not fresh(rows.get(t, {}))), key=lambda t: rows.get(t, {}).get("day", ""))[:BATCH]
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
        rows[t] = row(raw[t], fx, today) if t in raw else rows.get(t, {"why": "none"}) | {"day": today.isoformat(), "v": VERSION}
        rows[t]["theme"] = themes[t]
        if t in PAPER_PROFIT:
            rows[t]["why"] = "paper"
    VIEW.write_text(json.dumps({"updated": now.strftime("%Y-%m-%d %H:%M"), "levels": LEVELS, "payout": PAYOUT,
                                "market_pe": MARKET_PE, "cyclical": sorted(CYCLICAL), "curve": curve(),
                                "stocks": dict(sorted(rows.items()))},
                               ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"  valuation: {len(raw)} of {len(due)} refreshed")
    return len(raw)
