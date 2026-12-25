"""Small virtual pot: what it copies from the simulated account, what it refuses, and the VOO yardstick. Offline.

Most tests run the real account engine first, so a change in how it records fills shows up here."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd
import pytest

from hkstock import paper, paper_pot as pot

UTC = timezone.utc
ACCOUNT_START = datetime(2026, 12, 21, 0, 0, tzinfo=UTC)          # a week before the pot counts
DAYS = pd.bdate_range("2026-12-14", "2027-01-29")
BASE = {"0700.HK": 100.0, "0005.HK": 100.0, "AAPL": 100.0, "MSFT": 100.0, "NFLX": 100.0, "KO": 100.0, "BKNG": 2000.0,
        "VOO": 600.0, "^HSI": 25000.0, "^GSPC": 7000.0, "HKD=X": 7.8}
LOTS = {"0700.HK": 100, "0005.HK": 400}


def bars(overrides=None, actions=None):
    """Flat bars (open and close at the base price, 1% either side) unless overridden per ticker and date."""
    frames = {}
    for t, p in BASE.items():
        rows = {d: (p, p * 1.01, p * 0.99, p) for d in DAYS}
        for d, ohlc in (overrides or {}).get(t, {}).items():
            rows[pd.Timestamp(d)] = ohlc
        f = pd.DataFrame(list(rows.values()), index=list(rows), columns=["Open", "High", "Low", "Close"])
        f["Dividends"], f["Stock Splits"] = 0.0, 0.0
        for d, (div, split) in (actions or {}).get(t, {}).items():
            f.loc[pd.Timestamp(d), ["Dividends", "Stock Splits"]] = (div, split)
        frames[t] = f
    return paper.Bars(frames)


def from_day(day, price):
    """The same flat bar from `day` on."""
    return {d: (price, price * 1.01, price * 0.99, price) for d in DAYS if d >= pd.Timestamp(day)}


def order(i, day, ticker, shares, side="buy", **kw):
    """Placed at 08:00 Hong Kong time, so it works in both markets that day. Buys are at the market."""
    e = {"id": i, "t": f"{day}T00:00:00Z", "type": side, "side": side, "ticker": ticker, "shares": shares, "reason": "test", **kw}
    if ticker.endswith(".HK"):
        e["lot"] = LOTS[ticker]
    if side == "buy":
        e.setdefault("stop", 60.0)
    return e


def run(entries, b, now=datetime(2027, 1, 20, 0, 0, tzinfo=UTC)):
    """(pot to save, pot as it stands, account as it stands)"""
    final, live = paper.advance(paper.new_state(ACCOUNT_START), entries, b, now)
    return (*pot.advance(pot.new_state(final["start"]), final, live, b, LOTS, now), live)


def fill(usd=100.0):
    return usd * (1 + paper.SLIP["us"])          # what a market buy pays


def test_fees_match_interactive_brokers_published_example():
    assert pot.fee("hk", 1000, 50_000) == pytest.approx(91.43, abs=0.01)       # 1,000 shares at HK$50
    assert pot.fee("hk", 1000, 10_000) == pytest.approx(18 + 10 + 0.285)       # minimum commission
    assert pot.fee("us", 6, 1_200) == 1.0 and pot.fee("us", 1000, 5_000) == 5.0


def test_copies_only_buys_from_the_first_day_in_whole_lots_up_to_the_limit():
    st, _, account = run([order(1, "2026-12-22", "MSFT", 10), order(2, "2026-12-28", "AAPL", 30),
                          order(3, "2026-12-28", "0700.HK", 200)], bars())
    assert set(account["positions"]) == {"MSFT", "AAPL", "0700.HK"}
    assert set(st["positions"]) == {"AAPL", "0700.HK"}                          # MSFT was bought before the start
    a = st["positions"]["AAPL"]
    assert a["shares"] == 14 and 14 * fill() * 7.8 <= pot.PER_TRADE < 15 * fill() * 7.8
    assert a["spent"] == pytest.approx((14 * fill() + 1.0) * 7.8, abs=0.01)
    assert st["positions"]["0700.HK"]["shares"] == 100                          # one board lot is HK$10,010
    assert list(st["history"])[0] == "2026-12-28"


def test_every_buy_it_cannot_copy_is_listed_with_the_reason():
    st, _, _ = run([order(1, "2026-12-28", "AAPL", 10), order(2, "2026-12-28", "MSFT", 10),
                    order(3, "2026-12-29", "AAPL", 5), order(4, "2026-12-29", "0005.HK", 400),
                    order(5, "2026-12-29", "BKNG", 1), order(6, "2026-12-30", "NFLX", 5),
                    order(7, "2026-12-31", "KO", 5)], bars())
    assert set(st["positions"]) == {"AAPL", "MSFT", "NFLX"}
    why = {x["ticker"]: x["why"] for x in st["skipped"]}
    assert why["AAPL"] == "已經有貨,唔加注" and why["KO"] == "已經有 3 隻"
    assert why["0005.HK"] == "一手要 40,040 港元,超過每單上限" and why["BKNG"] == "一股要 15,608 港元,超過每單上限"
    assert len(st["skipped"]) == 4


def test_a_buy_is_cut_to_the_cash_left():
    st = {**pot.new_state("2026-12-21T00:00:00Z"), "cash": 5_000.0}
    pot._buy(st, {"ticker": "AAPL", "price": 100.0}, pot.START, 7.8, 1)
    assert st["positions"]["AAPL"]["shares"] == 6 and 0 <= st["cash"] < 780      # 6 x 780 + 7.8; a seventh does not fit
    pot._buy(st, {"ticker": "MSFT", "price": 100.0}, pot.START, 7.8, 1)
    assert "MSFT" not in st["positions"] and st["skipped"][0]["why"] == "現金唔夠"


def test_sells_the_same_part_as_the_account_and_counts_one_trade_when_out():
    e = [order(1, "2026-12-28", "AAPL", 30), order(2, "2026-12-30", "AAPL", 10, "sell"), order(3, "2027-01-05", "AAPL", 20, "sell")]
    b = bars({"AAPL": {**from_day("2026-12-30", 110.0), **from_day("2027-01-05", 120.0)}})
    half, _, _ = run(e, b, datetime(2027, 1, 4, 0, 0, tzinfo=UTC))
    assert half["positions"]["AAPL"]["shares"] == 10 and not half["trades"]      # a third of 14, rounded down, is 4
    st, _, _ = run(e, b)
    t, = st["trades"]
    out = [4 * 110 * 0.9995 - 1, 10 * 120 * 0.9995 - 1]
    assert t["shares"] == 14 and t["why"] == "跟模擬倉沽" and not st["positions"]
    assert t["pnl_hkd"] == pytest.approx((sum(out) - 14 * fill() - 1) * 7.8, abs=0.01)
    assert st["cash"] == pytest.approx(pot.CAPITAL + t["pnl_hkd"])


def test_a_board_lot_is_never_split():
    st, _, account = run([order(1, "2026-12-28", "0700.HK", 200), order(2, "2026-12-30", "0700.HK", 100, "sell")], bars())
    assert account["positions"]["0700.HK"]["shares"] == 100 and st["positions"]["0700.HK"]["shares"] == 100


def test_sells_at_eight_percent_when_the_account_stop_is_wider():
    st, _, account = run([order(1, "2026-12-28", "AAPL", 10, stop=80.0)], bars({"AAPL": {"2026-12-30": (95, 96, 91, 95)}}))
    assert "AAPL" in account["positions"] and "AAPL" not in st["positions"]
    t, = st["trades"]
    assert t["exit"] == pytest.approx(fill() * 0.92 * 0.9995) and t["why"] == "止蝕(8%)" and t["closed"] == "2026-12-30"


def test_the_account_stop_is_used_when_it_is_the_tighter_one():
    st, _, account = run([order(1, "2026-12-28", "AAPL", 10, stop=95.0)], bars({"AAPL": {"2026-12-30": (99, 99, 90, 91)}}))
    assert not account["positions"]
    t, = st["trades"]
    assert t["exit"] == pytest.approx(95 * 0.9995, abs=1e-4) and t["why"] == "止蝕"


def test_own_stop_comes_before_a_target_reached_the_same_day():
    st, _, account = run([order(1, "2026-12-28", "AAPL", 10, stop=80.0, target=110.0)],
                         bars({"AAPL": {"2026-12-30": (100, 111, 91, 105)}}))
    assert account["trades"][0]["why"] == "到目標" and st["trades"][0]["why"] == "止蝕(8%)"


def test_opens_nothing_new_once_the_loss_limit_is_reached():
    crash = from_day("2026-12-30", 75.0)                                        # opens 25% down, through every stop
    e = [order(i, "2026-12-28", t, 10, stop=70.0) for i, t in enumerate(("AAPL", "MSFT", "NFLX"), 1)]
    st, _, account = run([*e, order(4, "2027-01-05", "KO", 10)], bars({t: crash for t in ("AAPL", "MSFT", "NFLX")}))
    assert "KO" in account["positions"]
    assert st["halted"] == "2026-12-30" and st["history"]["2026-12-30"] <= pot.CAPITAL - pot.HALT_LOSS
    assert not st["positions"] and st["skipped"] == [{"date": "2027-01-05", "ticker": "KO", "why": "已經停手"}]


def test_dividend_and_split_follow_the_account():
    b = bars({"AAPL": from_day("2027-01-06", 50.0)}, {"AAPL": {"2026-12-30": (1.0, 0.0), "2027-01-06": (0.0, 2.0)}})
    st, _, account = run([order(1, "2026-12-28", "AAPL", 10)], b)
    p = st["positions"]["AAPL"]
    assert p["got"] == pytest.approx(14 * 1.0 * 0.7 * 7.8, abs=0.01)            # US dividend less 30%
    assert account["positions"]["AAPL"]["shares"] == 20 and p["shares"] == 28
    assert p["cap"] == pytest.approx(fill() * 0.92 / 2) and not st["trades"]    # the halved price is not a loss
    assert st["history"]["2027-01-06"] == pytest.approx(st["history"]["2027-01-05"])


def test_equity_is_the_capital_plus_every_profit_and_loss(monkeypatch):
    monkeypatch.setattr(paper, "names", dict)
    b = bars({"AAPL": {"2026-12-30": (95, 96, 90, 91)}, "MSFT": from_day("2026-12-31", 107.0),
              "HKD=X": from_day("2027-01-05", 7.75)}, {"MSFT": {"2027-01-04": (0.5, 0.0)}})
    now = datetime(2027, 1, 20, 0, 0, tzinfo=UTC)
    _, st, account = run([order(1, "2026-12-28", "AAPL", 10), order(2, "2026-12-28", "MSFT", 10),
                          order(3, "2026-12-29", "0700.HK", 100)], b, now)
    v = pot.view(st, account, b, now)
    assert len(v["trades"]) == 1 and len(v["positions"]) == 2
    assert v["equity"] == pytest.approx(pot.CAPITAL + sum(x["pnl_hkd"] for x in v["trades"] + v["positions"]), abs=0.05)
    assert v["equity"] == pytest.approx(v["cash"] + sum(x["value_hkd"] for x in v["positions"]), abs=0.05)


def test_voo_line_buys_at_the_first_open_and_keeps_taxed_dividends():
    b = bars({"VOO": {"2026-12-28": (610, 612, 605, 608), **from_day("2026-12-29", 620.0)}},
             {"VOO": {"2026-12-28": (9.0, 0.0), "2026-12-30": (2.0, 0.0)}})
    first, days = date(2026, 12, 28), [date(2026, 12, 27), date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30)]
    shares = (pot.CAPITAL / 7.8 - 1) / 610
    assert pot.voo_values(b, first, days) == pytest.approx(
        [pot.CAPITAL, shares * 608 * 7.8, shares * 620 * 7.8, shares * (620 + 1.4) * 7.8])      # no dividend on the day it was bought
    assert pot.voo_values(b, None, days) == [pot.CAPITAL] * 4


def test_before_the_first_day_there_is_nothing_but_the_capital(monkeypatch):
    monkeypatch.setattr(paper, "names", dict)
    b, now = bars(), datetime(2026, 12, 26, 0, 0, tzinfo=UTC)
    st, current, account = run([order(1, "2026-12-22", "AAPL", 10)], b, now)
    v = pot.view(current, account, b, now)
    assert (v["equity"], v["voo"], v["history"], v["positions"], v["trades"]) == (34_000.0, 34_000.0, [], [], [])


def test_sessions_in_progress_are_shown_but_not_saved_and_catching_up_gives_the_same_pot():
    e = [order(1, "2026-12-28", "AAPL", 30, stop=80.0), order(2, "2026-12-30", "AAPL", 10, "sell"), order(3, "2027-01-04", "MSFT", 5)]
    b = bars({"AAPL": {"2027-01-06": (95, 96, 91, 95)}})
    noon = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)                            # New York is open
    st, current, _ = run(e, b, noon)
    assert not st["positions"] and current["positions"]["AAPL"]["shares"] == 14
    saved = pot.new_state(paper.iso(ACCOUNT_START))
    for now in (noon, datetime(2026, 12, 31, 3, 0, tzinfo=UTC), datetime(2027, 1, 5, 15, 0, tzinfo=UTC), datetime(2027, 1, 20, 0, 0, tzinfo=UTC)):
        final, live = paper.advance(paper.new_state(ACCOUNT_START), e, b, now)
        saved, _ = pot.advance(saved, final, live, b, LOTS, now)
    assert saved == run(e, b)[0] and saved["trades"]


@pytest.fixture
def files(tmp_path, monkeypatch):
    for mod, names in ((paper, ("ORDERS", "STATE", "VIEW", "LOTS")), (pot, ("STATE", "VIEW"))):
        for n in names:
            monkeypatch.setattr(mod, n, tmp_path / f"{mod.__name__}_{n}.json")
    monkeypatch.setattr(paper, "refresh_lots", lambda: None)
    monkeypatch.setattr(paper, "dividend_outlook", lambda held, today: ({}, True))
    monkeypatch.setattr(paper, "names", dict)
    paper.write_json(paper.ORDERS, {"entries": [order(1, "2026-12-28", "AAPL", 10)]})
    paper.write_json(paper.STATE, paper.new_state(ACCOUNT_START))
    paper.write_json(paper.LOTS, LOTS)


def test_the_account_update_publishes_the_pot(files, monkeypatch):
    asked = []
    monkeypatch.setattr(paper, "download", lambda tickers, start: asked.extend(tickers) or bars())
    paper.update(datetime(2026, 12, 31, 3, 0, tzinfo=UTC))
    v = paper.read_json(pot.VIEW, None)
    assert "VOO" in asked and v["positions"][0]["ticker"] == "AAPL" and v["history"][-1][0] == "2026-12-31"
    assert v["updated"] == paper.read_json(paper.VIEW, None)["updated"]
    assert paper.read_json(pot.STATE, None)["through"] == paper.read_json(paper.STATE, None)["through"]


def test_a_missing_voo_price_leaves_the_last_pot_alone_and_the_account_goes_on(files, monkeypatch, capsys):
    b = bars()
    del b.frames["VOO"]
    monkeypatch.setattr(paper, "download", lambda tickers, start: b)
    paper.write_json(pot.VIEW, {"old": True})
    paper.update(datetime(2026, 12, 31, 3, 0, tzinfo=UTC))
    assert paper.read_json(paper.VIEW, None)["positions"] and paper.read_json(pot.VIEW, None) == {"old": True}
    assert not pot.STATE.exists() and "no price for VOO" in capsys.readouterr().out
