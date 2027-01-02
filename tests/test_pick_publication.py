"""Part 4 launch-day membership and strict publication receipt (offline)."""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from hkstock import data, measure

START = {"hk": date(2027, 1, 2), "us": date(2027, 1, 1)}
HKT = ZoneInfo("Asia/Hong_Kong")
UTC = ZoneInfo("UTC")
NY = ZoneInfo("America/New_York")


def prices(days=None, names=("A", "B")):
    days = pd.to_datetime(days or ["2026-12-31", "2027-01-04", "2027-01-05", "2027-01-06",
                                  "2027-01-07", "2027-01-08", "2027-01-11"])
    cols = [*names, "^I"]
    # Distinct entry and exit prices, consistent OHLCV. The same instant must
    # give the same next open and the same entire report, not just membership.
    shape = (len(days), len(cols))
    o = pd.DataFrame(np.arange(np.prod(shape)).reshape(shape) + 100., index=days, columns=cols)
    c = o * 1.001
    return data.Prices(c, c * 1.001, o * .999, o * 0 + 1e6, open=o)


def entry(stamp, **kw):
    return {"logged": stamp, "picks": ["A"], "universe": ["A", "B"], **kw}


def evaluate(m, stamp, *, start=None, p=None, source_key="2026-12-31"):
    # Retain the original source date; sample membership is publication DAY,
    # not a new source-key policy.
    log = {source_key: entry(stamp)}
    original = copy.deepcopy(log)
    report = measure.pick_record(p or prices(), log, "picks", "^I", m, start or START[m])
    assert log == original
    return report


@pytest.mark.parametrize("market,stamp,eligible", [
    ("us", "2027-01-01 05:06", False),
    ("us", "2027-01-01 08:32", False),
    ("us", "2026-12-31T16:06:00-05:00", False),
    ("us", "2026-12-31T21:06:00Z", False),
    ("us", "2027-01-01T12:59:59.999999+08:00", False),
    ("us", "2027-01-01T13:00:00+08:00", True),
    ("us", "2027-01-01T00:00:00-05:00", True),
    ("us", "2027-01-01T05:00:00Z", True),
    ("hk", "2027-01-01T15:59:59.999999Z", False),
    ("hk", "2027-01-01T16:00:00Z", True),
    ("hk", "2027-01-02 00:00", True),
    ("hk", "2027-01-02T00:00+0800", True),
    ("hk", "20270102T0000+08", True),
    ("hk", "20270101T160000Z", True),
])
def test_membership_is_market_local_day(market, stamp, eligible):
    r = evaluate(market, stamp)
    assert r["calls"] == int(eligible)
    assert r["pending"] == r["missing"] == r["invalid_logged"] == 0


@pytest.mark.parametrize("market,instant,day_idx", [
    ("us", datetime(2027, 1, 4, 9, 29, 59, tzinfo=NY), 1),
    ("us", datetime(2027, 1, 4, 9, 30, 0, tzinfo=NY), 2),
    ("us", datetime(2027, 1, 4, 9, 30, 1, tzinfo=NY), 2),
    ("hk", datetime(2027, 1, 4, 9, 29, 59, tzinfo=HKT), 1),
    ("hk", datetime(2027, 1, 4, 9, 30, 0, tzinfo=HKT), 2),
    ("hk", datetime(2027, 1, 4, 9, 30, 1, tzinfo=HKT), 2),
])
def test_exact_original_instant_keeps_strict_next_open_in_all_encodings(market, instant, day_idx):
    p = prices()
    values = [instant.astimezone(z).isoformat() for z in (HKT, UTC, NY)]
    values.append(instant.astimezone(HKT).replace(tzinfo=None).isoformat())
    results = [evaluate(market, v, p=p) for v in values]
    assert all(r == results[0] for r in results)
    r = results[0]
    assert (r["calls"], r["sessions"], r["invalid_logged"]) == (1, 5, 0)
    a, z = p.open["A"].iloc[day_idx], p.close["A"].iloc[day_idx+4]
    want = z/a-1-measure.side_cost(market, "buy", a)-z/a*measure.side_cost(market, "sell", z)
    assert r["net"]["mean"] == pytest.approx(100*want, abs=.00501)


@pytest.mark.parametrize("local_day,stamp", [
    (date(2027, 3, 15), "2027-03-15T00:00:00-04:00"),
    (date(2027, 11, 8), "2027-11-08T00:00:00-05:00"),
])
def test_dst_boundary_uses_market_calendar(local_day, stamp):
    t = datetime.fromisoformat(stamp)
    days = [d.isoformat() for d in pd.bdate_range(local_day, periods=6)]
    p = prices(days)
    assert evaluate("us", t.astimezone(UTC).isoformat(), start=local_day, p=p)["calls"] == 1
    assert evaluate("us", (t - pd.Timedelta(seconds=1)).astimezone(HKT).isoformat(),
                    start=local_day, p=p)["calls"] == 0


@pytest.mark.parametrize("stamp", [
    "", "junk", "2027-01-01", "20270101", "2027-01-01T08", "2027-01-01 8:30",
    "2027-01-01X08:30", "2027-01-01T08:30EST", "2027-02-29T00:00",
    "2027-01-01T24:00", "2027-01-01T08:60", "2027-01-01T08:30:60",
    "2027-01-01T08:30+08:60", "2027-01-01T08:30+24:00", "2027-01-01T08:30 ",
    "0001-01-01T00:00+23:59", "9999-12-31T23:59:59-23:59", [], {}, 0, True,
])
def test_malformed_receipt_does_not_abort_or_enter_scoring(stamp):
    log = {"bad": entry(stamp), "good": entry("2027-01-02 00:00")}
    before = copy.deepcopy(log)
    r = measure.pick_record(prices(), log, "picks", "^I", "hk", START["hk"])
    good = evaluate("hk", "2027-01-02 00:00")
    assert r == {**good, "invalid_logged": 1}
    assert log == before


def test_missing_legacy_receipt_empty_picks_and_price_missing_stay_distinct():
    log = {"a": {"picks": ["A"], "universe": ["A", "B"]}, "b": entry(None),
           "c": entry("bad", universe=[]), "d": entry("2027-01-02 00:00", picks=[]),
           "e": entry("2027-01-11 19:00"), "f": entry("2027-01-02 00:00")}
    p = prices()
    p.open.loc["2027-01-04", "B"] = np.nan
    r = measure.pick_record(p, log, "picks", "^I", "hk", START["hk"])
    assert (r["calls"], r["pending"], r["missing"], r["no_picks"], r["invalid_logged"]) == (0, 1, 1, 1, 0)


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js required for dashboard check")
def test_new_display_reports_only_explicit_invalid_receipt_count():
    html = (Path(__file__).resolve().parents[1] / "docs" / "index.html").read_text(encoding="utf-8")
    start, end = "  const pd = d.picks_daily, pr = ", "  if (pd)"
    fn = start + html.split(start, 1)[1].split(end, 1)[0]
    row = evaluate("us", "2027-01-01 05:06")
    scored = evaluate("us", "2027-01-01 13:00")
    fixtures = json.dumps([row, {**row, "invalid_logged": 2}, scored, {**scored, "invalid_logged": 1}])
    js = """const d={}, esc=x=>String(x), fpct=x=>String(x), fnum=x=>String(x);
""" + fn + f"""
const [a,b,c,e]={fixtures};
if(pr("系統",a).includes("發佈時間無效") || !pr("Claude",b).includes("發佈時間無效 2 次")
   || pr("系統",c).includes("發佈時間無效") || !pr("Claude",e).includes("發佈時間無效 1 次"))
   throw Error("invalid/stale receipt display");
const old={{...a}}; delete old.invalid_logged;
if(pr("系統",old)!==pr("系統",a))throw Error("older JSON changed");
"""
    subprocess.run(["node", "-e", js], check=True, capture_output=True, text=True)
