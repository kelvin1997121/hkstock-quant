from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
import subprocess
from zoneinfo import ZoneInfo

import pytest

from hkstock import data, market_days, paper, pipeline
from hkstock.universe import HK, US

HKT = timezone(timedelta(hours=8))


def test_known_holidays():
    assert market_days.is_holiday("hk", date(2026, 2, 17))      # Lunar New Year
    assert market_days.is_holiday("hk", date(2026, 4, 7))       # Ching Ming (moved)
    assert market_days.is_holiday("us", date(2026, 11, 26))     # Thanksgiving
    assert market_days.is_holiday("us", date(2026, 7, 3))       # Independence Day observed
    assert not market_days.is_holiday("hk", date(2026, 11, 10))
    assert not market_days.is_holiday("us", date(2026, 11, 10))


def test_holiday_session_is_closed_and_inactive():
    # 25 Dec 2026, 11:00 HKT: HK closed for Christmas
    assert data.market_session(HK, datetime(2026, 12, 25, 11, 0, tzinfo=HKT)) == "休市"
    assert not data.is_active(HK, datetime(2026, 12, 25, 11, 0, tzinfo=HKT))
    # Thanksgiving 26 Nov 2026, 11:00 New York = 00:00 HKT 27 Nov
    assert data.market_session(US, datetime(2026, 11, 27, 0, 0, tzinfo=HKT)) == "休市"
    assert not data.is_active(US, datetime(2026, 11, 27, 0, 0, tzinfo=HKT))
    # an ordinary weekday is still open
    assert data.market_session(HK, datetime(2026, 11, 10, 11, 0, tzinfo=HKT)) == "盤中"


def test_holidays_are_weekdays():
    for market in ("hk", "us"):
        for d in market_days.HOLIDAYS[market]:
            assert date.fromisoformat(d).weekday() < 5


def test_years_past_the_lists_are_computed():
    # past COVERED_UNTIL the exchange_calendars package answers, so the system never silently treats
    # Christmas or Lunar New Year as a trading day (and no test time-bomb stops the updates)
    assert market_days.is_holiday("us", date(2029, 12, 25))
    assert market_days.is_holiday("hk", date(2029, 12, 25))
    assert not market_days.is_holiday("us", date(2029, 12, 27))
    assert market_days.is_holiday("us", date(2028, 11, 23))       # listed year: Thanksgiving 2028


def test_upcoming_window():
    assert market_days.upcoming("us", date(2026, 11, 10), 60) == ["2026-11-26", "2026-12-25", "2027-01-01"]


@pytest.mark.parametrize("day", [24, 31])
def test_hk_half_day_auction_and_delay(day):
    # Continuous trading finishes 12:00, the auction may finish 12:10, and Yahoo is delayed.
    assert data.market_session(HK, datetime(2026, 12, day, 11, 59, tzinfo=HKT)) == "盤中"
    assert data.market_session(HK, datetime(2026, 12, day, 12, 10, tzinfo=HKT)) == "盤中"
    assert data.market_session(HK, datetime(2026, 12, day, 12, 24, tzinfo=HKT)) == "盤中"
    assert data.market_session(HK, datetime(2026, 12, day, 12, 25, tzinfo=HKT)) == "收市後"
    assert data.market_session(HK, datetime(2026, 12, day, 14, 30, tzinfo=HKT)) == "收市後"
    assert paper.finished_at("hk", date(2026, 12, day)) == datetime(2026, 12, day, 13, tzinfo=HKT)


def test_us_half_day_and_regular_boundaries():
    ny = ZoneInfo("America/New_York")
    assert data.market_session(US, datetime(2026, 12, 24, 13, 4, tzinfo=ny)) == "盤中"
    assert data.market_session(US, datetime(2026, 12, 24, 13, 5, tzinfo=ny)) == "收市後"
    assert data.market_session(US, datetime(2026, 12, 24, 14, tzinfo=ny)) == "收市後"
    assert data.market_session(US, datetime(2026, 12, 25, 14, tzinfo=ny)) == "休市"
    assert paper.finished_at("us", date(2026, 12, 24)) == datetime(2026, 12, 24, 14, tzinfo=ny)
    assert data.market_session(HK, datetime(2026, 12, 23, 14, 30, tzinfo=HKT)) == "盤中"
    assert data.market_session(HK, datetime(2026, 12, 23, 16, 24, tzinfo=HKT)) == "盤中"
    assert data.market_session(HK, datetime(2026, 12, 23, 16, 25, tzinfo=HKT)) == "收市後"
    assert paper.finished_at("hk", date(2026, 12, 23)) == datetime(2026, 12, 23, 17, tzinfo=HKT)
    assert data.market_session(US, datetime(2026, 12, 23, 14, tzinfo=ny)) == "盤中"
    assert data.market_session(US, datetime(2026, 7, 2, 16, 5, tzinfo=ny)) == "收市後"  # summer DST


def test_early_closes_window():
    assert market_days.upcoming_early_closes("hk", date(2026, 12, 22), 10) == ["2026-12-24", "2026-12-31"]
    assert market_days.upcoming_early_closes("us", date(2026, 12, 22), 10) == ["2026-12-24"]
    assert "2029-11-23" in market_days.upcoming_early_closes("us", date(2029, 11, 20), 7)


def test_daily_signal_gate_with_half_day():
    asof = "2026-12-24"
    early = data.market_session(HK, datetime(2026, 12, 24, 12, 10, tzinfo=HKT))
    late = data.market_session(HK, datetime(2026, 12, 24, 12, 30, tzinfo=HKT))
    assert not pipeline.can_record_signal(early, asof, asof, True)
    assert pipeline.can_record_signal(late, asof, asof, True)
    assert not pipeline.can_record_signal(late, "2026-12-23", asof, True)
    assert not pipeline.can_record_signal(late, asof, asof, False)
    assert not pipeline.can_record_signal("休市", asof, asof, True)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js needed for dashboard script regression")
def test_browser_session_matches_backend():
    # Execute the actual browser session function, using the same calendar payload as the backend.
    html = (Path(__file__).resolve().parents[1] / "docs" / "index.html").read_text()
    source = html.split("// stale-data warning:", 1)[1].split("function tzNow", 1)[1]
    source = "function tzNow" + source.split("// Claude's cloud routine", 1)[0]
    calendar = {key: {"market": {"holidays": market_days.upcoming(key, date(2026, 12, 22)),
                                 "early_closes": market_days.upcoming_early_closes(key, date(2026, 12, 22)),
                                 "analysis_end_hm": {"regular": market_days.analysis_end_hm(key),
                                                      "early": market_days.analysis_end_hm(key, True)}}}
                for key in ("hk", "us")}
    cases = [("hk", "2026-12-24T04:24:00Z"), ("hk", "2026-12-24T04:25:00Z"),
             ("hk", "2026-12-31T06:30:00Z"), ("hk", "2026-12-23T06:30:00Z"),
             ("hk", "2026-12-25T03:00:00Z"), ("hk", "2026-12-23T08:25:00Z"),
             ("us", "2026-12-24T18:04:00Z"), ("us", "2026-12-24T18:05:00Z"),
             ("us", "2026-12-24T19:00:00Z"), ("us", "2026-12-23T19:00:00Z"),
             ("us", "2026-12-25T19:00:00Z"), ("hk", "2026-12-26T03:00:00Z"),
             ("hk", "2026-12-23T00:30:00Z")]
    js = ("const DATA = " + json.dumps(calendar) + ";\n" + source +
          "\nconsole.log(JSON.stringify(" + json.dumps(cases) +
          ".map(([key,when]) => inSession(key,new Date(when)))));")
    actual = json.loads(subprocess.run(["node", "-e", js], capture_output=True, check=True, text=True).stdout)
    expected = [data.market_session({"hk": HK, "us": US}[key], datetime.fromisoformat(when)) == "盤中"
                for key, when in cases]
    assert actual == expected
