"""Virtual crypto pot: when it buys and sells, what a trade costs, how prices are taken in, and the VOO yardstick. Offline."""
from __future__ import annotations

import io
import json
import zipfile
from datetime import date, datetime, timedelta, timezone

import pytest

from hkstock import crypto_pot as pot

UTC, DAY = timezone.utc, timedelta(days=1)
KEEP = 1 - pot.COST


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    for name in ("PRICES", "VIEW", "SMALL_POT"):
        monkeypatch.setattr(pot, name, tmp_path / getattr(pot, name).name)


def market(closes=None, last="2027-12-31", opens=None, missing=()):
    """A stand-in for Binance: BTC at 100 and ETH at 50 unless `closes` {coin: {day: price from that day on}} says
    otherwise. A day opens where the one before closed, unless `opens` {(coin, day): price} says otherwise."""
    path = {}
    for c, base in (("BTC", 100.0), ("ETH", 50.0)):
        d, before, moves = pot.FIRST, base, (closes or {}).get(c, {})
        while d <= date.fromisoformat(last):
            close = moves.get(d.isoformat(), before)
            path[c, d.isoformat()] = ((opens or {}).get((c, d.isoformat()), before), close)
            d, before = d + DAY, close

    def file(coin, kind, stamp):
        month_over = kind == "daily" or (date.fromisoformat(stamp + "-01") + timedelta(days=32)).isoformat()[:7] <= last[:7]
        return {date.fromisoformat(d): p for (c, d), p in path.items()
                if c == coin and d.startswith(stamp) and month_over and (c, d) not in missing}
    return file


def run(day, **kw):
    """Update at noon UTC on the day after `day`, so that `day` is the last finished one; the page's file."""
    now = datetime.fromisoformat(day + "T12:00").replace(tzinfo=UTC) + DAY
    pot.update(now, market(**kw))
    return json.loads(pot.VIEW.read_text(encoding="utf-8"))


def test_buys_at_the_open_after_a_close_above_the_average_and_sells_after_one_below():
    closes = {"BTC": {"2026-12-29": 104.0, "2026-12-30": 110.0, "2027-01-02": 95.0}}
    assert run("2026-12-29", closes=closes)["equity"] == pot.CAPITAL            # the signal day itself: still cash
    v = run("2026-12-30", closes=closes)
    btc, eth = v["coins"]
    assert btc["held"] and btc["opened"] == "2026-12-30" and btc["entry"] == 104.0 and btc["since"] == "2026-12-29"
    assert btc["value_hkd"] == pytest.approx(17_000 * KEEP / 104 * 110, abs=0.01)
    assert not eth["held"] and eth["gap"] == 0 and eth["value_hkd"] == 17_000    # a close at the average is not above it
    v = run("2027-01-02", closes=closes)
    assert v["coins"][0]["held"] and not v["coins"][0]["above"]                  # below since this close, sold at the next open
    v = run("2027-01-03", closes=closes)
    back = 17_000 * KEEP / 104 * 95 * KEEP
    assert v["trades"] == [{"coin": "BTC", "name": "比特幣", "opened": "2026-12-30", "closed": "2027-01-03", "entry": 104.0,
                            "exit": 95.0, "pnl_hkd": round(back - 17_000, 2), "pnl_pct": round(back / 17_000 - 1, 4)}]
    assert v["equity"] == pytest.approx(17_000 + back, abs=0.01) and v["cash"] == v["equity"]
    assert v["fees"] == pytest.approx(17_000 * 0.0015 + 17_000 * KEEP / 104 * 95 * 0.0015, abs=0.01)


def test_starts_at_the_open_of_the_first_day_with_what_the_close_before_says():
    closes = {"BTC": {"2026-12-20": 105.0, "2026-12-28": 108.0, "2026-12-31": 90.0}}
    v = run("2026-12-27", closes=closes)
    assert v["history"] == [] and v["equity"] == pot.CAPITAL and v["coins"][0]["above"] and not v["coins"][0]["held"]
    v = run("2026-12-28", closes=closes)
    assert v["coins"][0]["opened"] == "2026-12-28" and v["coins"][0]["entry"] == 105.0
    # holding both buys Ether too, which the pot leaves in cash
    btc = 17_000 * KEEP / 105 * 108
    assert v["history"] == [["2026-12-28", round(btc + 17_000, 2), round(btc + 17_000 * KEEP, 2), None]]


def test_a_day_is_taken_in_only_when_both_coins_and_every_day_before_are_there():
    v = run("2026-12-30", missing={("ETH", "2026-12-29")})
    assert v["asof"] == "2026-12-28" and pot.load()[-1][0] == date(2026, 12, 28)
    v = run("2026-12-31")
    assert v["asof"] == "2026-12-31" and [r[0][-2:] for r in v["history"]] == ["28", "29", "30", "31"]
    days = [d for d, _ in pot.load()]
    assert days == [pot.FIRST + i * DAY for i in range(len(days))]


def test_kept_prices_stay_when_the_source_changes_them():
    run("2026-12-30")
    kept = pot.PRICES.read_text(encoding="utf-8")
    run("2026-12-31", closes={"BTC": {"2026-12-29": 300.0, "2026-12-30": 100.0}})
    assert pot.PRICES.read_text(encoding="utf-8") == kept + "2026-12-31,100.0,100.0,50.0,50.0\n"


def test_an_open_far_from_the_close_before_is_refused_and_nothing_is_written():
    run("2026-12-28")
    before = pot.PRICES.read_text(encoding="utf-8"), pot.VIEW.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        run("2026-12-30", opens={("ETH", "2026-12-30"): 5.0})
    assert before == (pot.PRICES.read_text(encoding="utf-8"), pot.VIEW.read_text(encoding="utf-8"))


def test_nothing_is_written_until_a_day_is_added():
    first = run("2026-12-28")
    assert pot.update(datetime(2026, 12, 29, 22, tzinfo=UTC), market()) is False
    assert pot.update(datetime(2026, 12, 30, 1, tzinfo=UTC), market(last="2026-12-28")) is False    # day not out yet
    assert json.loads(pot.VIEW.read_text(encoding="utf-8")) == first


def test_without_prices_there_is_no_page_file():
    with pytest.raises(RuntimeError):
        pot.update(datetime(2026, 12, 29, tzinfo=UTC), lambda *a: {})
    assert not pot.VIEW.exists() and not pot.PRICES.exists()


@pytest.mark.parametrize("voo, passed", [(33_000.0, True), (35_000.0, False)])
def test_judged_once_after_a_year_against_voo_from_the_small_pot(voo, passed):
    small = {"start": "2026-12-28", "capital": 34_000.0, "history": [["2026-12-28", 34_000.0, 34_100.0], ["2027-12-24", 34_000.0, voo]]}
    pot.SMALL_POT.write_text(json.dumps(small), encoding="utf-8")
    v = run("2027-12-26")
    assert v["result"] is None and v["history"][0][3] == 34_100.0
    v = run("2027-12-28")                                                    # judged on the last day of the year, VOO's last session
    assert v["review"] == "2027-12-28" and v["result"] == {"pot": 34_000.0, "voo": voo, "passed": passed}
    assert v["voo_ret"] == round(voo / 34_000 - 1, 4)
    pot.SMALL_POT.write_text(json.dumps({**small, "start": "2027-03-01"}), encoding="utf-8")     # another start: not comparable
    v = run("2027-12-29")
    assert v["voo_ret"] is None and v["result"] is None


def test_reads_both_kinds_of_binance_file(monkeypatch):
    class Answer:
        def __init__(self, text):
            self.status_code = 200 if text else 404
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("x.csv", text or "")
            self.content = buf.getvalue()

        def raise_for_status(self):
            assert self.status_code == 200
    asked = []
    text = ("open_time,open,high,low,close\n1735603200000,92800.5,95000,92000,93500.25,1,1735689599999\n"
            "1735689600000000,93500.25,95000,92000,94100,1,1735775999999999\n")
    monkeypatch.setattr("requests.get", lambda url, timeout: asked.append(url) or Answer("" if "2030" in url else text))
    assert pot._file("BTC", "monthly", "2024-12") == {date(2024, 12, 31): (92800.5, 93500.25), date(2025, 1, 1): (93500.25, 94100.0)}
    assert asked == [pot.SOURCE + "/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2024-12.zip"]
    assert pot._file("BTC", "daily", "2030-01-01") == {}
