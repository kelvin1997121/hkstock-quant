"""市場情緒: the VIX and CNN's Fear & Greed index, for the card on the page.

For reading the market and sizing trades only. Nothing here feeds the scores, the market condition, the
candidate lists or the simulated account.

CNN turns automated clients away, so the readings come from a public copy that is refreshed from CNN after
each US session (23:00 UTC on weekdays): github.com/whit3rabbit/fear-greed-data, MIT licence. They are
therefore the last finished session's. The page shows a fresher VIX from the market data when it has one.

BANDS says what the S&P 500 did in the 10 sessions after each VIX level, 1990-01-02 to 2026-12-10. How it was
measured, and what was found for the Fear & Greed index: research/2026-12-26_vix_fear_greed.md.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import market_days
from .data import DOCS, now_hkt

VIEW = DOCS / "sentiment.json"
SOURCE = "https://raw.githubusercontent.com/whit3rabbit/fear-greed-data/main/json/cnn_output.json"
SESSIONS = 252            # one year of history on the page
RATINGS = ("extreme fear", "fear", "neutral", "greed", "extreme greed")
PARTS = ("market_momentum_sp500", "stock_price_strength", "stock_price_breadth", "put_call_options",
         "market_volatility_vix", "junk_bond_demand", "safe_haven_demand")
BANDS = [  # VIX from (inclusive) and to; average, share of rises and 5th percentile of the next 10 sessions, %;
           # size = tenths of the calm-market position that carry the same 10-session risk
    {"lo": 0, "hi": 15, "name": "平靜", "days": 2963, "mean": 0.25, "up": 62, "worst": -3.0, "size": 10},
    {"lo": 15, "hi": 20, "name": "正常", "days": 2894, "mean": 0.36, "up": 60, "worst": -4.2, "size": 7},
    {"lo": 20, "hi": 30, "name": "緊張", "days": 2705, "mean": 0.35, "up": 57, "worst": -5.7, "size": 5},
    {"lo": 30, "hi": None, "name": "恐慌", "days": 737, "mean": 1.04, "up": 64, "worst": -9.9, "size": 3},
]
ALL_DAYS = {"days": 9299, "mean": 0.37, "up": 60, "worst": -4.7}
# VIX below 15 while the S&P's own last 20 days were rough, as the market-condition card warns (volatility above
# the 85th percentile of its year): the next 10 sessions swung this much more, in %, than after other calm days
ROUGH = {"days": 185, "more": 22, "size": 8}


def last_session(now: datetime) -> str:
    """Date of the latest US session that has closed."""
    ny = now.astimezone(ZoneInfo("America/New_York"))
    day = ny.date()
    close = market_days.close_hour("us", market_days.is_early_close("us", day)) * 100 + 15
    if ny.hour * 100 + ny.minute < close:
        day -= timedelta(days=1)
    while day.weekday() >= 5 or market_days.is_holiday("us", day):
        day -= timedelta(days=1)
    return day.isoformat()


def _series(block: dict) -> dict[str, float]:
    """{date: value}; the last point of a date wins."""
    points = sorted(block["data"], key=lambda p: p["x"])
    return {datetime.fromtimestamp(p["x"] / 1000, timezone.utc).date().isoformat(): float(p["y"]) for p in points}


def summarise(payload: dict) -> dict:
    """What the page needs from a copy of CNN's data. Raises when the copy does not look right."""
    fng, vix = _series(payload["fear_and_greed_historical"]), _series(payload["market_volatility_vix"])
    now, asof = payload["fear_and_greed"], max(vix)
    fng[asof] = now["score"]
    days = [d for d in sorted(vix) if d in fng][-SESSIONS:]
    scores = [now[k] for k in ("score", "previous_1_week", "previous_1_month", "previous_1_year")]
    parts = [[k, payload[k]["score"], payload[k]["rating"]] for k in PARTS]
    if len(days) < 60 or not all(0 <= s <= 100 for s in scores + [p[1] for p in parts]) or not 5 < vix[asof] < 150 \
            or any(r not in RATINGS for r in [now["rating"], *(p[2] for p in parts)]):
        raise ValueError("fear & greed copy looks wrong")
    r = lambda v: round(float(v), 1)
    return {"asof": asof,
            "fng": {"score": r(scores[0]), "rating": now["rating"], "week": r(scores[1]), "month": r(scores[2]),
                    "year": r(scores[3]), "parts": [[k, r(s), t] for k, s, t in parts]},
            "vix": {"close": round(vix[asof], 2)},
            "history": [[d, r(fng[d]), round(vix[d], 2)] for d in days],
            "bands": BANDS, "all": ALL_DAYS, "rough": ROUGH}


def _fetch() -> dict:
    import requests
    res = requests.get(SOURCE, timeout=45)
    res.raise_for_status()
    return res.json()


def update(now: datetime | None = None, fetch=_fetch) -> bool:
    """Refresh docs/sentiment.json when a US session has closed since the last reading. True if it changed."""
    now = now or now_hkt()
    old = json.loads(VIEW.read_text(encoding="utf-8")) if VIEW.exists() else {}
    latest = last_session(now)
    if old.get("asof", "") >= latest:
        return False
    new = summarise(fetch())
    asof = datetime.strptime(new["asof"], "%Y-%m-%d").date()
    if new["asof"] > latest or asof.weekday() >= 5 or market_days.is_holiday("us", asof):
        raise ValueError("sentiment source is not a completed US trading session")
    if new["asof"] <= old.get("asof", ""):       # the copy has not been refreshed yet
        return False
    new = {"updated": now.strftime("%Y-%m-%d %H:%M"), **new}
    VIEW.write_text(json.dumps(new, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"  sentiment: {new['asof']} fear & greed {new['fng']['score']}, VIX {new['vix']['close']}")
    return True
