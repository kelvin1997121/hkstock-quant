"""Common-date paper benchmark must never imply that an unopened market has finished."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from hkstock import paper, paper_bench


HKT = ZoneInfo("Asia/Hong_Kong")


def ts(stamp):
    return datetime.fromisoformat(stamp).replace(tzinfo=HKT)


class CalendarBars:
    """Only the requested exact finished-session index receipts are available."""

    def __init__(self, now, missing=()):
        self.now = now
        self.missing = set(missing)
        self.queries = []

    def get(self, ticker, day):
        market = next(m for m in ("hk", "us") if paper.INDEX[m] == ticker)
        assert paper.is_trading(market, day)
        assert paper.finished_at(market, day) <= self.now
        self.queries.append((market, day))
        return None if (market, day) in self.missing else {"o": 100, "c": 100}


def check(start, stamp, expected, markets, missing=()):
    now = ts(stamp)
    bars = CalendarBars(now, missing)
    cal = paper_bench._calendar(bars, ts(start), now)
    assert cal[-1] == (date.fromisoformat(expected), markets)
    assert all(paper.finished_at(m, d) <= now for d, ms in cal for m in ms)
    assert all(m in ms for d, ms in cal for m in ("hk", "us")
               if paper.is_trading(m, d)
               and paper.local_dt(m, d, 9, 30) > ts(start)
               and (m, d) not in missing)
    return cal


def test_new_year_common_date_does_not_advance_and_retreat():
    start = "2026-12-29 00:00"
    for stamp in ("2027-01-01 23:35", "2027-01-02 18:00", "2027-01-04 16:59",
                  "2027-01-04 17:00", "2027-01-04 21:35", "2027-01-04 22:29",
                  "2027-01-04 22:35", "2027-01-05 05:59"):
        check(start, stamp, "2026-12-31", ["hk", "us"])
    check(start, "2027-01-05 06:00", "2027-01-04", ["hk", "us"])


def test_single_market_holidays_do_not_block_other_market():
    # US Martin Luther King Jr. Day, HK normal session.
    check("2027-01-14 00:00", "2027-01-18 16:59", "2027-01-15", ["hk", "us"])
    check("2027-01-14 00:00", "2027-01-18 17:00", "2027-01-18", ["hk"])
    # HK Lunar New Year holiday, US normal session.
    check("2027-02-04 00:00", "2027-02-09 05:59", "2027-02-05", ["hk", "us"])
    check("2027-02-04 00:00", "2027-02-09 06:00", "2027-02-08", ["us"])


def test_summer_clock_uses_exchange_close_and_no_future_bar():
    start = "2027-07-02 00:00"
    for stamp in ("2027-07-06 17:00", "2027-07-06 21:29", "2027-07-06 21:30",
                  "2027-07-07 04:59"):
        check(start, stamp, "2027-07-05", ["hk"])
    check(start, "2027-07-07 05:00", "2027-07-06", ["hk", "us"])


def test_early_close_and_missing_index_grace_are_preserved():
    # 24 Dec 2026: HK half-day and US early close (14:00 EST final = 03:00 HKT).
    start = "2026-12-22 00:00"
    check(start, "2026-12-24 13:00", "2026-12-23", ["hk", "us"])
    check(start, "2026-12-25 02:59", "2026-12-23", ["hk", "us"])
    check(start, "2026-12-25 03:00", "2026-12-24", ["hk", "us"])
    # A missing finished-session index remains blocked during the existing two-day grace.
    missing = (("us", date(2027, 1, 4)),)
    check("2026-12-29 00:00", "2027-01-05 06:00", "2026-12-31", ["hk", "us"], missing)
    # Existing after-two-days missing-index closure semantics are not altered.
    cal = check("2026-12-29 00:00", "2027-01-07 06:00", "2027-01-06", ["hk", "us"], missing)
    assert (date(2027, 1, 4), ["hk"]) in cal


def test_intraday_account_start_excludes_pre_start_open():
    # Account opened after HK market already opened; existing semantics start at US open.
    start = "2027-01-04 15:00"
    now = ts("2027-01-04 21:35")
    assert paper_bench._calendar(CalendarBars(now), ts(start), now) == []
    check(start, "2027-01-05 06:00", "2027-01-04", ["us"])
