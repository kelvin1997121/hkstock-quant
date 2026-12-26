"""Growth asked for by a price: the arithmetic, the inputs, and the once-a-day refresh. Offline."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from hkstock import valuation as v
from hkstock.data import HKT
from hkstock.universe import HK, US

NOW = datetime(2026, 12, 28, 8, 45, tzinfo=HKT)
FX = {"USD": 1.0, "HKD": 7.8, "CNY": 7.0}


def raw(**kw):
    return {"price": 100.0, "ccy": "USD", "eps0": 4.0, "eps1": 5.0, "eps_ccy": "USD", "n": 20, "year_end": "2026-12-31",
            "pe_past": 25.0, "target": 120.0, "target_n": 30} | kw


@pytest.fixture
def view(tmp_path, monkeypatch):
    monkeypatch.setattr(v, "VIEW", tmp_path / "valuation.json")
    return v.VIEW


def stocks(view):
    return json.loads(view.read_text(encoding="utf-8"))["stocks"]


@pytest.mark.parametrize("pe, resale, payout", [(5.0, 5.3, 0.4), (8.0, 6.5, 0.6), (16.4, 16.4, 0.6), (60.0, 12.0, 0.6)])
def test_a_buyer_at_the_growth_asked_for_really_earns_ten_percent(pe, resale, payout):
    g = v.growth_asked(pe, resale, payout) / 100
    worth = sum(payout * (1 + g) ** (t - 1) / 1.1 ** t for t in range(1, 11)) + resale * ((1 + g) / 1.1) ** 10
    assert worth == pytest.approx(pe, rel=0.002)


def test_growth_asked_for_rises_with_price_and_stays_on_the_curve():
    asked = [v.growth_asked(pe, 16.4, 0.6) for pe in (6, 10, 16.4, 25, 50, 180)]
    assert asked == sorted(asked) and 5.5 < asked[2] < 7            # an average multiple asks for average growth
    assert v.growth_asked(0.5, 16.4, 0.6) == -30 and v.growth_asked(5000, 16.4, 0.6) == 60


def test_profit_is_weighted_by_how_much_of_the_year_is_left():
    today = date(2026, 12, 28)
    assert v.next_12_months(4, 8, today + timedelta(days=365), today) == 4         # a year that has just begun
    assert v.next_12_months(4, 8, today + timedelta(days=73), today) == pytest.approx(7.2)
    assert v.next_12_months(4, 8, date(2026, 12, 1), today) == 8                    # over, but not yet reported


def test_forecasts_in_another_currency_are_converted():
    r = v.row(raw(price=390.0, ccy="HKD", eps0=20.0, eps1=20.0, eps_ccy="CNY"), FX, NOW.date())
    assert r["eps"] == pytest.approx(20 * 7.8 / 7.0, rel=1e-4) and r["pe"] == 17.5 and "why" not in r


@pytest.mark.parametrize("change, why", [
    ({"eps1": None}, "none"), ({"eps_ccy": None}, "none"), ({"price": None}, "none"), ({"year_end": None}, "none"),
    ({"eps0": -1.0, "eps1": -0.5}, "loss"),
    ({"eps0": 160.0, "eps1": 160.0}, "odd"),            # a P/E below 1: wrong currency or share ratio
    ({"eps0": 0.9, "eps1": 0.9}, "odd"),                # forward P/E 111 against 25 on past profit
])
def test_says_why_growth_cannot_be_worked_out(change, why):
    r = v.row(raw(**change), FX, NOW.date())
    assert r["why"] == why and r["target"] == 120.0


def test_resale_multiple_is_the_sector_median_but_never_above_the_market():
    banks, chips = HK.themes["中資金融保險"], US.themes["AI晶片"]
    robots = HK.themes["機器人及自動化"]                 # only two with figures: falls back to the whole market
    rows = {t: {"pe": p} for t, p in zip(banks, (5, 6, 7, 8, 9))} | {t: {"pe": 40.0} for t in chips}
    rows |= {t: {"pe": 30.0} for t in list(robots)[:2]} | {list(chips)[0]: {"pe": 40.0, "why": "odd"}}
    out = v.resale(rows)
    assert out[list(banks)[0]] == 7 and out[list(chips)[1]] == v.MARKET_PE and list(chips)[0] not in out
    assert out[list(robots)[0]] == 8                    # median of 5, 6, 7, 8, 9, 30, 30


def test_whole_pool_is_refreshed_once_a_day_in_batches(view):
    asked = []
    fetch = lambda t: asked.append(t) or raw()
    pool = len(HK.names()) + len(US.names())
    runs = 0
    while v.update(NOW + timedelta(minutes=15 * runs), fetch, lambda c: FX):
        runs += 1
    assert len(asked) == len(set(asked)) == len(stocks(view)) == pool and runs == -(-pool // v.BATCH)
    assert v.update(NOW + timedelta(hours=9), fetch, lambda c: FX) == 0 and len(asked) == pool
    assert v.update(NOW + timedelta(days=1), fetch, lambda c: FX) == v.BATCH


def test_one_failure_keeps_yesterdays_figures_and_an_outage_changes_nothing(view):
    v.BATCH, keep = 200, v.BATCH
    try:
        v.update(NOW, lambda t: raw(), lambda c: FX)
        def one_fails(t):
            if t == "NVDA":
                raise OSError("no answer")
            return raw(price=200.0)
        v.update(NOW + timedelta(days=1), one_fails, lambda c: FX)
        got, before = stocks(view), view.read_text(encoding="utf-8")
        assert got["NVDA"]["pe"] == 20.0 and got["AMD"]["pe"] == 40.0
        assert v.update(NOW + timedelta(days=1, hours=1), one_fails, lambda c: FX) == 0      # not asked again today
        def refused(t):
            raise OSError("too many requests")
        for fetch, rates in ((refused, lambda c: FX), (lambda t: raw(eps_ccy="CNY"), lambda c: {"USD": 1.0})):
            with pytest.raises(RuntimeError):
                v.update(NOW + timedelta(days=2), fetch, rates)
            assert view.read_text(encoding="utf-8") == before
    finally:
        v.BATCH = keep


def test_page_gets_everything_it_needs(view):
    v.update(NOW, lambda t: raw(), lambda c: FX)
    d = json.loads(view.read_text(encoding="utf-8"))
    r = next(x for x in d["stocks"].values() if "exit" in x)
    assert {"eps", "pe", "up", "exit", "theme", "ccy", "target", "target_n", "n", "day"} <= set(r)
    assert [x[0] for x in d["curve"]] == list(range(-30, 61)) and d["levels"][-1][0] is None
    assert set(d["payout"]) == {"hk", "us"} and set(d["cyclical"]) < set(HK.themes) | set(US.themes)


class Ticker:
    """What yfinance hands back, with the forecasts dated the way Yahoo dates them."""
    def __init__(self, end="2027-01-31", **info):
        self.info = {"currentPrice": 141.83, "currency": "USD", "trailingPE": 24.0, "targetMeanPrice": 239.11,
                     "numberOfAnalystOpinions": 57, "nextFiscalYearEnd": 1769817600} | info      # 2026-01-31, a year behind
        self.earnings_estimate = pd.DataFrame({"avg": [2.4, 2.9, 9.66, 16.61], "numberOfAnalysts": [40, 38, 50, 52],
                                               "currency": "USD"}, index=["0q", "+1q", "0y", "+1y"])
        if end:
            trend = {"trend": [{"period": "0q", "endDate": "2026-10-31"}, {"period": "0y", "endDate": end}]}
            self._analysis = type("A", (), {"_fetch_earnings_trend": staticmethod(lambda: trend)})


def test_reads_yahoos_answer(monkeypatch):
    import yfinance
    monkeypatch.setattr(yfinance, "Ticker", lambda t: Ticker())
    r = v._fetch("NVDA")
    assert (r["eps0"], r["eps1"], r["eps_ccy"], r["n"], r["target_n"]) == (9.66, 16.61, "USD", 52, 57)
    assert r["year_end"] == "2027-01-31"                      # the forecast's own date, not the company page's
    got = v.row(r, FX, date(2026, 12, 28))
    assert got["pe"] == pytest.approx(141.83 / (9.66 * 34 / 365 + 16.61 * 331 / 365), abs=0.05) and got["up"] == 0.719
    monkeypatch.setattr(yfinance, "Ticker", lambda t: Ticker(end=None))
    assert v._fetch("NVDA")["year_end"] == "2026-01-31"       # falls back when yfinance changes inside


def test_reads_an_empty_answer(monkeypatch):
    import yfinance
    t = Ticker()
    t.info, t.earnings_estimate, t._analysis = {"regularMarketPrice": 3.2, "currency": "HKD"}, pd.DataFrame(), None
    monkeypatch.setattr(yfinance, "Ticker", lambda _: t)
    assert v.row(v._fetch("1109.HK"), FX, NOW.date())["why"] == "none"
