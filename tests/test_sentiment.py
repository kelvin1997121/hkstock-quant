"""Market mood card: which session a reading belongs to, when a new copy is fetched, and what is refused. Offline."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from hkstock import sentiment as s

UTC = timezone.utc


def payload(last="2026-12-24", score=54.29, vix=14.82, n=300):
    """Shaped like CNN's answer: one point per session at midnight UTC, and a later one for the last session."""
    days = pd.bdate_range(end=last, periods=n)
    ms = lambda t: t.timestamp() * 1000
    def block(values, rating="neutral"):
        pts = [{"x": ms(d), "y": v, "rating": rating} for d, v in zip(days, values)]
        return {"data": pts, "score": 50.0, "rating": rating}
    fg = block([40.0] * n)
    fg["data"].append({"x": ms(days[-1] + pd.Timedelta(hours=23, minutes=59)), "y": score, "rating": "neutral"})
    out = {k: block([1.0] * n) for k in s.PARTS}
    out["market_volatility_vix"] = block([20.0] * (n - 1) + [vix])
    return out | {"fear_and_greed_historical": fg,
                  "fear_and_greed": {"score": score, "rating": "neutral", "previous_1_week": 37.4,
                                     "previous_1_month": 10.96, "previous_1_year": 58.0}}


@pytest.fixture
def view(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "VIEW", tmp_path / "sentiment.json")
    return s.VIEW


@pytest.mark.parametrize("utc, session", [
    ("2026-12-24T17:00", "2026-12-23"),      # Christmas Eve, still trading
    ("2026-12-24T22:00", "2026-12-24"),
    ("2026-12-26T12:00", "2026-12-24"),      # Christmas Day and the weekend are not sessions
    ("2026-12-28T20:00", "2026-12-24"),      # Monday 15:00 in New York
    ("2026-12-28T21:20", "2026-12-28"),
])
def test_last_finished_us_session(utc, session):
    assert s.last_session(datetime.fromisoformat(utc).replace(tzinfo=UTC)) == session


def test_summary_uses_the_latest_reading_and_one_year_of_history():
    v = s.summarise(payload())
    assert v["asof"] == "2026-12-24" and v["fng"]["score"] == 54.3 and v["vix"]["close"] == 14.82
    assert (v["fng"]["week"], v["fng"]["month"], v["fng"]["year"]) == (37.4, 11.0, 58.0)
    assert len(v["history"]) == s.SESSIONS and v["history"][-1] == ["2026-12-24", 54.3, 14.82]
    assert v["history"][-2][1:] == [40.0, 20.0] and len(v["fng"]["parts"]) == 7


def test_a_copy_made_after_midnight_utc_still_belongs_to_the_session():
    p = payload(last="2026-12-23")
    p["fear_and_greed_historical"]["data"][-1]["x"] += 2 * 3600 * 1000      # 01:59 UTC on the 24th
    v = s.summarise(p)
    assert v["asof"] == "2026-12-23" and v["history"][-1] == ["2026-12-23", 54.3, 14.82]


def test_fetches_only_when_a_session_has_closed_since(view):
    calls = []
    fetch = lambda last: lambda: calls.append(1) or payload(last)
    now = datetime(2026, 12, 23, 23, 30, tzinfo=UTC)
    assert s.update(now, fetch("2026-12-23")) and json.loads(view.read_text())["asof"] == "2026-12-23"
    assert not s.update(datetime(2026, 12, 24, 15, 0, tzinfo=UTC), fetch("2026-12-24")) and len(calls) == 1
    # closed, but the copy has not been refreshed yet: keep the old reading and ask again next time
    assert not s.update(datetime(2026, 12, 24, 21, 40, tzinfo=UTC), fetch("2026-12-23")) and len(calls) == 2
    assert json.loads(view.read_text())["asof"] == "2026-12-23"
    assert s.update(datetime(2026, 12, 25, 0, 30, tzinfo=UTC), fetch("2026-12-24"))
    assert json.loads(view.read_text())["asof"] == "2026-12-24"


@pytest.mark.parametrize("bad", [
    lambda p: p["fear_and_greed"].update(score=430.0),
    lambda p: p["fear_and_greed"].update(rating="unknown"),
    lambda p: p["market_volatility_vix"]["data"][-1].update(y=0.0),
    lambda p: p.pop("put_call_options"),
])
def test_a_broken_copy_is_refused_and_the_old_reading_stays(view, bad):
    s.update(datetime(2026, 12, 23, 23, 30, tzinfo=UTC), lambda: payload("2026-12-23"))
    before, p = view.read_text(), payload()
    bad(p)
    with pytest.raises((ValueError, KeyError)):
        s.update(datetime(2026, 12, 26, 0, 0, tzinfo=UTC), lambda: p)
    assert view.read_text() == before


def test_bands_cover_every_vix_and_risk_grows_with_it():
    b = s.BANDS
    assert b[0]["lo"] == 0 and b[-1]["hi"] is None and all(x["hi"] == y["lo"] for x, y in zip(b, b[1:]))
    assert [x["worst"] for x in b] == sorted((x["worst"] for x in b), reverse=True)
    assert [x["size"] for x in b] == sorted((x["size"] for x in b), reverse=True)
    assert sum(x["days"] for x in b) == s.ALL_DAYS["days"]


def test_a_failing_card_never_stops_the_analysis(monkeypatch, capsys):
    from hkstock import __main__ as run
    done = []
    monkeypatch.setattr(run.data, "is_active", lambda m: False)
    monkeypatch.setattr(run.sentiment, "update", lambda: 1 / 0)
    monkeypatch.setattr(run.valuation, "update", lambda: done.append(1))
    monkeypatch.setattr(run.crypto_pot, "update", lambda: done.append(2))
    run.main(["--market", "auto"])
    assert done == [1, 2] and "::warning::hkstock.sentiment not updated" in capsys.readouterr().out

@pytest.mark.parametrize("utc, session", [
    ("2026-12-24T18:14", "2026-12-23"),
    ("2026-12-24T18:15", "2026-12-24"),
    ("2026-11-27T18:14", "2026-11-25"),
    ("2026-11-27T18:15", "2026-11-27"),
    ("2026-12-28T21:14", "2026-12-24"),
    ("2026-12-28T21:15", "2026-12-28"),
])
def test_session_close_plus_existing_buffer(utc, session):
    assert s.last_session(datetime.fromisoformat(utc).replace(tzinfo=UTC)) == session


@pytest.mark.parametrize("utc,last", [
    ("2026-12-24T19:00", "2026-12-25"),  # future holiday
    ("2026-12-28T22:00", "2026-12-25"),  # past holiday
    ("2026-12-28T22:00", "2026-12-27"),  # past weekend
    ("2026-12-28T22:00", "2026-12-29"),  # future trading day
])
def test_refuse_future_and_nontrading_session_without_overwriting(view, utc, last):
    assert s.update(datetime(2026, 12, 23, 23, 30, tzinfo=UTC), lambda: payload("2026-12-23"))
    before = view.read_text()
    p = payload(last)
    # The synthetic business-date fixture omits weekends, so explicitly append
    # the suspect provider observation on the targeted calendar date.
    target = datetime.fromisoformat(last).replace(tzinfo=UTC).timestamp() * 1000
    vix = p["market_volatility_vix"]["data"]
    if vix[-1]["x"] != target:
        vix.append(dict(vix[-1], x=target))
    assert s.summarise(p)["asof"] == last
    with pytest.raises(ValueError):
        s.update(datetime.fromisoformat(utc).replace(tzinfo=UTC), lambda: p)
    assert view.read_text() == before


def test_accept_valid_half_day_after_buffer(view):
    assert s.update(datetime(2026, 12, 23, 23, 30, tzinfo=UTC), lambda: payload("2026-12-23"))
    assert not s.update(datetime(2026, 12, 24, 18, 14, tzinfo=UTC), lambda: payload("2026-12-24"))
    assert s.update(datetime(2026, 12, 24, 18, 15, tzinfo=UTC), lambda: payload("2026-12-24"))
    assert json.loads(view.read_text())["asof"] == "2026-12-24"
