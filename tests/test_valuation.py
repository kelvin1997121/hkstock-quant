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
    return {"price": 100.0, "ccy": "USD", "eps0": 4.0, "eps1": 5.0, "eps_ccy": "USD", "up": 0.25, "basis": "normalized",
            "n": 20, "year_end": "2026-12-31", "pe_past": 25.0, "target": 120.0, "target_n": 30} | kw


@pytest.fixture
def view(tmp_path, monkeypatch):
    monkeypatch.setattr(v, "VIEW", tmp_path / "valuation.json")
    return v.VIEW


def stocks(view):
    return json.loads(view.read_text(encoding="utf-8"))["stocks"]


@pytest.mark.parametrize("pe, payout, sells_at", [(5.0, 0.4, 5.0), (8.8, 0.6, 8.8), (16.4, 0.6, 16.4), (60.0, 0.6, 16.4)])
def test_a_buyer_at_the_growth_asked_for_really_earns_ten_percent(pe, payout, sells_at):
    g = v.growth_asked(pe, payout) / 100
    worth = sum(payout * (1 + g) ** (t - 1) / 1.1 ** t for t in range(1, 11)) + sells_at * ((1 + g) / 1.1) ** 10
    assert worth == pytest.approx(pe, rel=0.002)


def test_below_the_market_multiple_growth_fills_what_the_payout_leaves():
    assert v.growth_asked(6.3, 0.4) == pytest.approx(10 - 40 / 6.3, abs=0.02)      # a bank: no re-rating assumed
    assert v.growth_asked(23.0, 0.4) > 10 - 40 / 23.0                              # dearer: the multiple shrinks too


def test_growth_asked_for_rises_with_price_and_stays_on_the_curve():
    asked = [v.growth_asked(pe, 0.6) for pe in (3, 6, 10, 16.4, 25, 50, 180)]
    assert asked == sorted(asked) and 5.5 < asked[3] < 7            # an average multiple asks for average growth
    assert v.growth_asked(0.5, 0.6) == -30 and v.growth_asked(5000, 0.6) == 60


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


def test_one_failure_keeps_yesterdays_figures_and_an_outage_changes_nothing(view, monkeypatch):
    monkeypatch.setattr(v, "BATCH", 200)
    v.update(NOW, lambda t: raw(), lambda c: FX)
    def one_fails(t):
        if t == "NVDA":
            raise OSError("no answer")
        return raw(price=200.0)
    v.update(NOW + timedelta(days=1), one_fails, lambda c: FX)
    got, before = stocks(view), view.read_text(encoding="utf-8")
    assert got["NVDA"]["pe"] == 20.0 and got["AMD"]["pe"] == 40.0
    assert got["NVDA"]["day"] == NOW.date().isoformat()
    assert got["NVDA"]["attempt_status"] == "fetch_failed"
    assert got["NVDA"]["last_attempt_day"] == (NOW + timedelta(days=1)).date().isoformat()
    assert v.update(NOW + timedelta(days=1, hours=1), one_fails, lambda c: FX) == 0      # not asked again today
    def refused(t):
        raise OSError("too many requests")
    for fetch, rates in ((refused, lambda c: FX), (lambda t: raw(eps_ccy="CNY"), lambda c: {"USD": 1.0})):
        with pytest.raises(RuntimeError):
            v.update(NOW + timedelta(days=2), fetch, rates)
        assert view.read_text(encoding="utf-8") == before


def test_page_gets_everything_it_needs(view):
    v.update(NOW, lambda t: raw(), lambda c: FX)
    d = json.loads(view.read_text(encoding="utf-8"))
    assert all({"eps", "pe", "up", "theme", "ccy", "target", "target_n", "n", "day"} <= set(r) for r in d["stocks"].values())
    assert [x[0] for x in d["curve"]] == list(range(-30, 61)) and d["levels"][-1][0] is None
    assert set(d["payout"]) == {"hk", "us"} and set(d["cyclical"]) | v.PAPER_PROFIT < {*HK.themes, *US.themes, *HK.names(), *US.names()}


class Ticker:
    """What yfinance hands back: per basis (this year, next year, analysts, next year's analysts), dated by Yahoo."""
    def __init__(self, end="2027-01-31", usual=(9.66, 16.61, 57), plain=(9.70, 16.70, 57), gaap=(9.40, 16.00, 30), **info):
        self.info = {"currentPrice": 141.83, "currency": "USD", "trailingPE": 24.0, "targetMeanPrice": 239.11,
                     "numberOfAnalystOpinions": 57, "nextFiscalYearEnd": 1769817600} | info      # 2026-01-31, a year behind
        table = lambda e: pd.DataFrame({"avg": [2.4, 2.9, *e[:2]], "numberOfAnalysts": [40, 38, e[2], e[-1]], "currency": "USD"},
                                       index=["0q", "+1q", "0y", "+1y"]) if e else pd.DataFrame()
        self.get_earnings_estimate = lambda methodology=None: table({"normalized": plain, "gaap": gaap, None: usual}[methodology])
        if end:
            trend = {"trend": [{"period": "0q", "endDate": "2026-10-31"}, {"period": "0y", "endDate": end}]}
            self._analysis = type("A", (), {"_fetch_earnings_trend": staticmethod(lambda basis: trend)})


def fetched(monkeypatch, **kw):
    import yfinance
    monkeypatch.setattr(yfinance, "Ticker", lambda t: Ticker(**kw))
    return v._fetch("ANY")


def test_reads_yahoos_answer(monkeypatch):
    r = fetched(monkeypatch)
    assert (r["eps0"], r["eps1"], r["eps_ccy"], r["n"], r["target_n"]) == (9.70, 16.70, "USD", 57, 57)
    assert r["year_end"] == "2027-01-31"                      # the forecast's own date, not the company page's
    got = v.row(r, FX, date(2026, 12, 28))
    assert got["pe"] == pytest.approx(141.83 / (9.70 * 34 / 365 + 16.70 * 331 / 365), abs=0.05) and got["up"] == 0.722
    assert fetched(monkeypatch, end=None)["year_end"] == "2026-01-31"       # falls back when yfinance changes inside


NAN = float("nan")


@pytest.mark.parametrize("tables, got", [
    # SpaceX: most analysts forecast after one-off items
    ({"plain": (0.31, 3.32, 18), "gaap": (0.31, 3.97, 37)}, (0.31, 3.97, "gaap", 37, 9.71)),
    # Alphabet: the same, but gains on its investments swell this year; growth is read before them
    ({"plain": (12.6, 15.4, 25), "gaap": (19.6, 15.0, 53)}, (19.6, 15.0, "gaap", 53, 0.222)),
    # Palo Alto: most forecast before them, and Yahoo has no such figure for next year (its usual table mixes the two)
    ({"plain": (4.27, NAN, 54, 0), "gaap": (1.60, 2.16, 20), "usual": (4.27, 2.16, 54, 20)}, (4.27, None, "normalized", 0, None)),
    # BYD: a few forecast next year only
    ({"plain": (NAN, 5.4, 0, 6), "gaap": (3.87, 4.83, 20)}, (3.87, 4.83, "gaap", 20, 0.248)),
    ({"plain": (), "gaap": (), "usual": (2.0, 2.2, 9)}, (2.0, 2.2, None, 9, 0.1)),
    ({"plain": (-0.5, 1.0, 9), "gaap": ()}, (-0.5, 1.0, "normalized", 9, None)),
])
def test_both_years_follow_the_basis_most_analysts_use(monkeypatch, tables, got):
    r = fetched(monkeypatch, **tables)
    assert (r["eps0"], r["eps1"], r["basis"], r["n"], r["up"]) == got
    assert (v.row(r, FX, NOW.date()).get("why") == "none") == (got[1] is None)


def test_one_missing_exchange_rate_does_not_cost_the_others(monkeypatch):
    def download(tickers, period):
        if tickers == ["EUR=X"]:
            raise RuntimeError("database is locked")
        return pd.DataFrame({("Close", tickers[0]): [6.9, 7.0, NAN]})
    monkeypatch.setattr(v.data, "_download", download)
    assert v._rates({"USD", "CNY", "EUR", "HKD"}) == {"USD": 1.0, "CNY": 7.0, "HKD": 7.0}


def test_bitcoin_gains_are_not_valued_as_profit(view, monkeypatch):
    monkeypatch.setattr(v, "BATCH", 200)
    v.update(NOW, lambda t: raw(), lambda c: FX)
    assert {t for t, r in stocks(view).items() if "why" in r} == {"MSTR"} and stocks(view)["MSTR"]["why"] == "paper"


def test_reads_an_empty_answer(monkeypatch):
    r = fetched(monkeypatch, end=None, usual=(), plain=(), gaap=(), nextFiscalYearEnd=None)
    assert v.row(r, FX, NOW.date())["why"] == "none"


def test_new_kind_of_figures_refreshes_every_stock_the_same_day(view, monkeypatch):
    monkeypatch.setattr(v, "BATCH", 200)
    pool = len(HK.names()) + len(US.names())
    assert v.update(NOW, lambda t: raw(), lambda c: FX) == pool and v.update(NOW, lambda t: raw(), lambda c: FX) == 0
    monkeypatch.setattr(v, "VERSION", v.VERSION + 1)
    def one_fails(t):
        if t == "ASML":
            raise OSError("no answer")
        return raw()
    assert v.update(NOW, one_fails, lambda c: FX) == pool - 1
    assert v.update(NOW, lambda t: raw(), lambda c: FX) == 1             # its figures are still the old kind

def test_receipt_distinguishes_fetch_and_conversion_attempts(view, monkeypatch):
    monkeypatch.setattr(v, "BATCH", 200)
    d1 = NOW + timedelta(days=1)
    clock = lambda day: lambda: day + timedelta(seconds=7)
    v.update(NOW, lambda _: raw(), lambda _: FX, receipt_clock=clock(NOW))
    before = stocks(view)["NVDA"].copy()
    assert before["received_at"] == (NOW + timedelta(seconds=7)).isoformat()
    assert before["last_attempt_day"] == NOW.date().isoformat()
    assert before["attempt_status"] == "received"

    def missing_fx(t):
        return raw(eps_ccy="EUR") if t == "NVDA" else raw(price=200.0)

    v.update(d1, missing_fx, lambda _: FX, receipt_clock=clock(d1))
    after = stocks(view)["NVDA"]
    assert all(after[k] == before[k] for k in ("day", "eps", "pe", "up", "target", "received_at"))
    assert after["last_attempt_day"] == d1.date().isoformat() and after["attempt_status"] == "fx_unavailable"
    assert stocks(view)["AMD"]["received_at"] == (d1 + timedelta(seconds=7)).isoformat()
    assert v.update(d1 + timedelta(hours=1), missing_fx, lambda _: FX, receipt_clock=clock(d1)) == 0
    d2 = d1 + timedelta(days=1)
    v.update(d2, lambda _: raw(price=300.0), lambda _: FX, receipt_clock=clock(d2))
    assert stocks(view)["NVDA"]["received_at"] == (d2 + timedelta(seconds=7)).isoformat()
    assert stocks(view)["NVDA"]["attempt_status"] == "received"


def test_legacy_schema_does_not_invent_receipt_and_retries_old_version(view, monkeypatch):
    monkeypatch.setattr(v, "BATCH", 200)
    v.update(NOW, lambda _: raw(), lambda _: FX, receipt_clock=lambda: NOW)
    old = json.loads(view.read_text(encoding="utf-8"))
    # Simulate an old disk snapshot with ambiguous dates. Not a real past receipt.
    for r in old["stocks"].values():
        r["v"] = v.VERSION - 1
        for k in ("received_at", "last_attempt_day", "attempt_v", "attempt_status"):
            r.pop(k)
    view.write_text(json.dumps(old), encoding="utf-8")
    old_nvda = old["stocks"]["NVDA"]
    def fail(t):
        if t == "NVDA":
            raise OSError("mock failure")
        return raw(price=200.0)
    d1 = NOW + timedelta(days=1)
    v.update(d1, fail, lambda _: FX, receipt_clock=lambda: d1)
    row = stocks(view)["NVDA"]
    assert "received_at" not in row
    assert row["day"] == old_nvda["day"] and row["pe"] == old_nvda["pe"]
    assert row["v"] == v.VERSION - 1 and row["attempt_v"] == v.VERSION
    assert row["attempt_status"] == "fetch_failed" and row["last_attempt_day"] == d1.date().isoformat()
    assert v.update(d1, lambda _: raw(), lambda _: FX, receipt_clock=lambda: d1 + timedelta(seconds=20)) == 1
    assert stocks(view)["NVDA"]["received_at"] == (d1 + timedelta(seconds=20)).isoformat()


@pytest.mark.parametrize("change, rates", [
    ({"price": float("nan")}, FX), ({"price": float("inf")}, FX),
    ({"price": 0}, FX), ({"price": -1}, FX),
    ({"eps0": float("nan")}, FX), ({"eps0": float("inf")}, FX),
    ({"eps0": 0.00001, "eps1": 0.00001, "pe_past": None}, FX),
    ({"ccy": "HKD"}, FX | {"HKD": float("inf")}),
    ({"ccy": "HKD"}, FX | {"HKD": 0}),
    ({"ccy": "HKD"}, FX | {"HKD": float("nan")}),
    ({"year_end": "bogus"}, FX),
])
def test_invalid_or_zero_rounded_inputs_do_not_produce_valuation(change, rates):
    row = v.row(raw(**change), rates, NOW.date())
    assert row["why"] == "none"
    assert "eps" not in row and "pe" not in row
    json.dumps(row, allow_nan=False)


def test_turnaround_still_allowed_and_optional_nonfinite_fields_sanitised():
    row = v.row(raw(eps0=-0.5, eps1=4.0, target=float("nan"), up=float("inf")), FX, NOW.date())
    assert "why" not in row
    assert row["target"] is None and row["up"] is None
    json.dumps(row, allow_nan=False)


def test_invalid_downloaded_fx_is_not_used(monkeypatch):
    monkeypatch.setattr(v.data, "_download", lambda tickers, period:
                        pd.DataFrame({("Close", tickers[0]): [float("inf")]}))
    assert v._rates({"HKD", "USD"}) == {"USD": 1.0}

def test_both_display_cards_update_together_from_main_without_market_pipeline(view, monkeypatch, tmp_path):
    from datetime import timezone
    from hkstock import __main__ as run, sentiment
    from tests.test_sentiment import payload

    monkeypatch.setattr(v, "BATCH", 200)
    sentiment_view = tmp_path / "sentiment.json"
    monkeypatch.setattr(sentiment, "VIEW", sentiment_view)
    monkeypatch.setattr(run.data, "is_active", lambda _: False)
    def should_not_run(*args, **kw):
        raise AssertionError("offline display-card fixture must not run live pipeline")
    monkeypatch.setattr(run.pipeline, "run", should_not_run)
    valuation_update, sentiment_update = v.update, sentiment.update
    monkeypatch.setattr(v, "update", lambda: valuation_update(NOW, lambda _: raw(), lambda _: FX, receipt_clock=lambda: NOW))
    monkeypatch.setattr(sentiment, "update", lambda: sentiment_update(
        datetime(2026, 12, 24, 18, 15, tzinfo=timezone.utc), lambda: payload("2026-12-24")))
    monkeypatch.setattr(run.crypto_pot, "update", lambda: None)
    run.main(["--market", "auto"])
    assert stocks(view)["NVDA"]["received_at"] == NOW.isoformat()
    assert json.loads(sentiment_view.read_text())["asof"] == "2026-12-24"
