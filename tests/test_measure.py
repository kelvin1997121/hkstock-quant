"""Costs, fills, matched benchmarks and the daily portfolio t of PREREG_2027-01-02. Offline."""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from hkstock import data, indicators, levels, measure, paper, paper_bench, plans, plans_daily, scoring

UTC = timezone.utc


# ---------------------------------------------------------------- part 1
def world(seed=1, n=900, k=40, vol=.02):
    rng = np.random.default_rng(seed)
    idx, cols = pd.bdate_range("2020-01-01", periods=n), [f"S{i:02d}" for i in range(k)]
    f = lambda x: pd.DataFrame(x, idx, cols)
    path = np.exp(np.cumsum(rng.normal(0, vol / 2, (2 * n, k)), 0)) * 50
    o, c = path[0::2], path[1::2]
    hi = np.maximum(o, c) * (1 + rng.exponential(.003, (n, k)))
    lo = np.minimum(o, c) * (1 - rng.exponential(.003, (n, k)))
    return data.Prices(f(c), f(hi), f(lo), f(np.full((n, k), 1e6)), open=f(o))


def test_registered_cost_of_a_round_trip():
    trip = lambda m, p: measure.side_cost(m, "buy", p) + measure.side_cost(m, "sell", p)
    assert trip("hk", 50) == pytest.approx(.0065, abs=.0002) and trip("us", 200) == pytest.approx(.0026, abs=.0001)
    assert measure.side_cost("hk", "buy", 50, double=True) == 2 * measure.side_cost("hk", "buy", 50)


def test_random_prices_earn_nothing_before_costs_and_lose_them_after():
    gross, net, cost = [], [], []
    for seed in range(8):
        p = world(seed)
        s = pd.DataFrame(np.random.default_rng(seed + 99).random(p.close.shape), p.close.index, p.close.columns)
        r = measure.score_test(p, s, "hk", 5, 5)
        gross.append(r["gross"]); net.append(r["net"]); cost.append(r["cost"])
    assert abs(np.mean(gross)) < .12 and np.mean(net) == pytest.approx(np.mean(gross) - np.mean(cost), abs=.02)
    assert .4 < np.mean(cost) < .65                 # ten of forty at random: about three quarters change each time


def test_names_that_stay_pay_nothing_and_each_sleeve_has_its_own_basket():
    p = world()
    fixed = pd.DataFrame(np.tile(np.arange(40.), (900, 1)), p.close.index, p.close.columns)
    r = measure.score_test(p, fixed, "hk", 5, 5)
    assert r["cost"] * r["n"] == pytest.approx(.65, abs=.02 + .005 * r["n"])      # one way in, one way out
    flip = fixed.copy()
    flip.iloc[20::40] = -flip.iloc[20::40]           # odd long-score dates prefer the opposite names
    long = measure.score_test(p, flip, "hk", 20, 60)
    assert long["cost"] > .5                         # within a sleeve (every third date) the basket turns over


def test_entry_is_the_next_open_not_the_signal_close():
    p = world()
    s = pd.DataFrame(np.tile(np.arange(40.), (900, 1)), p.close.index, p.close.columns)
    a = measure.score_test(p, s, "us", 5, 5)
    p.close = p.close * 1.0
    p.close.iloc[::5] *= 1.0001                      # the signal day's close plays no part in the result
    p.high = p.high * 1.01
    assert measure.score_test(p, s, "us", 5, 5)["gross"] == a["gross"]
    p.open.iloc[6, 0] = np.nan                       # one missing entry price: the whole date goes
    b = measure.score_test(p, s, "us", 5, 5)
    assert b["missing_dates"] >= 1 and b["n"] < a["n"]


def trade(o, h, l, c, mult=0, stop=95., target=110.):
    return measure._level_trade(o, h, l, c, stop, target, 5., "hk", mult)


def test_level_trade_rules():
    assert trade([100, 90], [101, 92], [99, 88], [100, 91]) == ("stop", pytest.approx(-2.0))      # gap: worse than -1R
    assert trade([100, 100], [101, 111], [99, 94], [100, 100]) == ("stop", pytest.approx(-1.0))   # both touched
    assert trade([100, 112], [101, 113], [99, 111], [100, 112]) == ("target", pytest.approx(2.4))
    assert trade([100, 100], [101, 101], [99, 99], [100, 102]) == ("open", pytest.approx(.4))
    assert trade([100, 100], [101, 101], [99, 99], [100, 102], 2)[1] < trade([100, 100], [101, 101], [99, 99], [100, 102], 1)[1] < .4


def test_level_backtest_loses_the_costs_on_random_prices_and_runs_end_to_end():
    res = []
    for seed in range(4):
        p = world(seed)
        f = indicators.features(p)
        cols = list(p.close.columns)
        out = measure.backtests(p, scoring.short_score(f, cols), scoring.long_score(f, cols), levels.frames(p, f), "hk")
        res.append(out["plan"])
        assert out["short"]["n"] > 100 and out["long"]["n"] > 10
    assert all(r["double_r"] < r["mean_r"] < r["gross_r"] for r in res) and abs(np.mean([r["gross_r"] for r in res])) < .12
    p.open = None
    assert measure.backtests(p, None, None, None, "hk") is None


def test_opens_are_never_filled_in():
    p = world(n=5)
    raw = pd.concat({"Open": p.open.copy()}, axis=1)
    raw.loc[raw.index[1], ("Open", "S00")] = np.nan
    raw.loc[raw.index[2], ("Open", "S01")] = 1e9
    o = data._opens(raw, p)
    assert np.isnan(o.iloc[1, 0]) and np.isnan(o.iloc[2, 1]) and o.notna().sum().sum() == 5 * 40 - 2
    assert p.completed_through(p.close.index[3].date(), "盤中").close.shape[0] == 3


def test_future_prices_change_no_score_or_level():
    p = world(3, n=500)
    cols, t = list(p.close.columns), 400
    q = copy.deepcopy(p)
    for name in ("close", "high", "low", "volume", "open"):
        getattr(q, name).iloc[t + 1:] *= np.random.default_rng(0).uniform(.3, 3, (499 - t, 40))
    def outputs(x):
        f = indicators.features(x)
        return [scoring.short_score(f, cols), scoring.long_score(f, cols), *levels.frames(x, f).values()]
    for a, b in zip(outputs(p), outputs(q)):
        pd.testing.assert_frame_equal(a.iloc[:t + 1], b.iloc[:t + 1])


# ---------------------------------------------------------------- the t
def test_daily_portfolio_t_is_fair_on_noise_where_the_signal_day_t_is_not():
    rng, runs, n, hold = np.random.default_rng(5), 4000, 120, 10
    daily = naive = 0
    w = np.minimum(np.minimum(np.arange(1, n + hold), hold), np.arange(n + hold - 1, 0, -1)) / hold
    for _ in range(runs):
        x = rng.normal(0, 1, n + hold - 1)
        daily += measure.portfolio_t(x * w)["t"] >= 2
        c = np.concatenate([[0], np.cumsum(x)])
        days = c[hold:] - c[:-hold]
        naive += days.mean() / (days.std(ddof=1) / np.sqrt(n)) >= 2
    assert .015 <= daily / runs <= .035 and naive / runs > .15


# ---------------------------------------------------------------- part 3
DAYS = pd.bdate_range("2027-01-04", "2027-03-31")


def bars(seed=0, names=("0700.HK", "AAPL"), flat=False):
    rng, out = np.random.default_rng(seed), {}
    for t in (*names, "^HSI", "^GSPC", "2800.HK", "SPY", "HKD=X"):
        o = np.full(len(DAYS), 100.) if flat else 100 * np.exp(np.cumsum(rng.normal(0, .01, len(DAYS))))
        c = o * (1 if flat else np.exp(rng.normal(0, .008, len(DAYS))))
        f = pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.004, "Low": np.minimum(o, c) * .996, "Close": c}, DAYS)
        f["Dividends"], f["Stock Splits"] = 0., 0.
        out[t] = f
    out["HKD=X"][["Open", "High", "Low", "Close"]] = 7.8
    return paper.Bars(out)


def ct_bars(seed=0):
    b = bars(seed)
    for t in ("AAPL", "^GSPC", "SPY"):
        f = b.frames[t]
        b.frames[t] = f[[paper.is_trading("us", d.date()) for d in f.index]]
    return b


def us_log(b, n=30, t="AAPL"):
    log = {"us": {}}
    for d in b.frames[t].index[:n]:
        px = b.get(t, d.date())["c"]
        log["us"][d.date().isoformat()] = {"plans": [
            {"t": t, "eh": round(px * 1.001, 2), "el": px, "stop": round(px * .97, 2), "t1": round(px * 1.03, 2)},
            {"t": "BAD", "eh": 1, "stop": 2, "t1": 3, "out": {"status": "invalid", "final": True}}]}
    return log


def scored(b, log, start=date(2027, 1, 4), now=datetime(2027, 3, 31, 23, tzinfo=UTC)):
    store = {}
    assert plans.score(log, "us", now, download=lambda *a: b, daily=store, start_day=start, receipt_at=now)
    return store


def test_daily_results_add_up_to_each_plan_and_the_old_outcome_is_untouched():
    b = ct_bars(4)
    b.frames["AAPL"].loc[DAYS[6], "Dividends"] = .5
    old, log = us_log(b), us_log(b)
    plans.score(old, "us", datetime(2027, 3, 31, 23, tzinfo=UTC), download=lambda *a: b)
    store = scored(b, log)
    assert log == old                                # the earlier record is byte for byte what it was
    n = 0
    for day, e in log["us"].items():
        o = e["plans"][0]["out"]
        if o["status"] == "done":
            p = store["us"]["plans"][f"{day}|AAPL"]
            assert sum(v[0] for v in p.values()) == pytest.approx(o["net"], abs=3e-5)
            assert sum(v[2] for v in p.values()) == pytest.approx(o["idx"], abs=3e-5)
            i = b.get("^GSPC", date.fromisoformat(o["in"])), b.get("^GSPC", date.fromisoformat(o["out"]))
            if not o["at_open"]:
                assert sum(v[1] for v in p.values()) == pytest.approx(i[1]["c"] / i[0]["c"] - 1, abs=1e-5)
            n += 1
    assert n > 10
    s = plans_daily.summarise(log, store, "us", date(2027, 1, 4))
    assert s["signal_days"] == 30 and s["invalid"] == 30 and s["done"] == n
    done = [e["plans"][0]["out"]["net"] for e in log["us"].values() if e["plans"][0]["out"]["status"] == "done"]
    assert s["net"]["mean"] == pytest.approx(sum(done) / 30, abs=2e-5)        # unfilled plans count as cash


def test_sample_starts_on_the_first_day_and_never_skips_an_unfinished_one():
    b = ct_bars(4)
    log = us_log(b)
    start = b.frames["AAPL"].index[10].date()
    store = scored(b, log, start)
    assert min(k[:10] for k in store["us"]["plans"]) >= start.isoformat()
    assert plans_daily.summarise(log, store, "us", start)["days_logged"] == 20
    log["us"][b.frames["AAPL"].index[12].date().isoformat()]["plans"][0]["out"] = {"status": "open", "final": False}
    assert plans_daily.summarise(log, store, "us", start)["signal_days"] == 2
    assert not plans_daily.eligible("hk", "2027-02-01", {}, start)
    assert plans_daily.eligible("hk", "2027-02-01", {"cohort": "hk_grid_v1"}, start)


def test_a_plan_without_an_index_price_waits_and_is_asked_for_again():
    b = ct_bars(4)
    log = us_log(b, 5)
    hole = copy.deepcopy(b)
    first = scored(b, copy.deepcopy(log))["us"]["plans"]
    d_in = min(min(p) for p in first.values())
    hole.frames["^GSPC"] = hole.frames["^GSPC"].drop(pd.Timestamp(d_in))
    store = scored(hole, log)
    waiting = plans_daily.owed(store, log, "us", date(2027, 1, 4))
    assert waiting and all((e["plans"][0]["out"])["final"] for e in log["us"].values())
    log["evaluated"] = {}
    assert plans.score(log, "us", datetime(2027, 3, 31, 23, tzinfo=UTC), download=lambda *a: b, daily=store, start_day=date(2027, 1, 4), receipt_at=datetime(2027, 3, 31, 23, tzinfo=UTC))
    assert store["us"]["plans"] == first


def test_index_dividend_counts_for_the_index_side():
    b = bars(flat=True)
    b.frames["SPY"].loc[DAYS[3], "Dividends"] = 1.0
    m = plans_daily._index_moves(b, "us", DAYS[1].date(), DAYS[5].date(), [d.date() for d in DAYS], False)
    assert sum(m.values()) == pytest.approx(.01 * .7) and m[DAYS[3].date().isoformat()] == pytest.approx(.007)


def test_daily_verdict_needs_the_full_sample_and_all_three_figures():
    x = lambda mean, t: {"mean": mean, "raw_mean": mean, "t": t, "t_nw": t}
    s = {"signal_days": 120, "done": 150, "sessions": 130, "net": x(.01, 2.1), "excess": x(.01, 2.1),
         "excess_open": x(.01, 2.1), "win_rate": .5, "fill_rate": .9}
    assert plans_daily.verdict(s)["pass"]
    assert not plans_daily.verdict({**s, "excess_open": x(.01, 1.99)})["pass"]
    assert not plans_daily.verdict({**s, "net": x(.01, None)})["pass"]
    assert plans_daily.verdict({**s, "signal_days": 119}) is None and plans_daily.verdict({**s, "done": 149}) is None
    store = {"verdict": {"us_ct_v1": {"taken": "then", "pass": False}}}
    v = plans_daily.build_view({}, store, {"us": date(2027, 1, 4)}, datetime(2027, 9, 1, tzinfo=UTC))
    assert v["markets"]["us_ct_v1"]["verdict"]["taken"] == "then"


# ---------------------------------------------------------------- part 2
def fill(d, t, side, n, px, why="單號 1", fee=0., fx=7.8):
    return {"date": DAYS[d].date().isoformat(), "ticker": t, "side": side, "shares": n, "price": px, "fee_hkd": fee, "fx": fx, "why": why}


def account(fills, **kw):
    return {"start": "2027-01-03T00:00:00Z", "capital": 1e5, "positions": {}, "fills": fills, "trades": [], "dividends": [], **kw}


NOW = datetime(2027, 3, 31, 23, tzinfo=UTC)


def learn(st, b, **over):
    store = {}
    paper_bench.learn_buys(store, st, b, download=lambda *a: b)
    for v in store["buys"].values():
        v.update(over)
    return store


def test_an_account_holding_only_the_index_fund_matches_benchmark_a():
    b = bars(7, names=("0700.HK",))
    for c in ("Open", "High", "Low", "Close"):
        b.frames["2800.HK"][c] = b.frames["^HSI"][c] / 10       # a perfect tracker
    b.frames["2800.HK"].loc[DAYS[9], "Dividends"] = .2
    px = b.get("2800.HK", DAYS[2].date())["o"]
    st = account([fill(2, "2800.HK", "buy", 5000, px)],
                 dividends=[{"date": DAYS[9].date().isoformat(), "ticker": "2800.HK", "kind": "div", "net_hkd": 1000.}])
    r = paper_bench.compare(st, b, learn(st, b), NOW)
    assert r["account"] == pytest.approx(r["main"]["a_free"], abs=.01) and r["account"] != 0
    assert r["asof"] == "2027-03-31" and not r["enough"]


def test_money_goes_in_and_out_with_the_account():
    b = bars(8)
    d = [x.date() for x in DAYS]
    fills = [fill(1, "AAPL", "buy", 10, 90.), fill(5, "AAPL", "sell", 4, 95., "a"), fill(9, "AAPL", "sell", 6, 95., "b")]
    st = account(fills)
    store = learn(st, b, beta=1., at_open=False)
    ix = lambda k: b.get("^GSPC", d[k])["c"]
    want = 900 * 7.8 * (.4 * ix(5) / ix(1) + .6 * ix(9) / ix(1) - 1)
    got = paper_bench.index_path(st, b, d, store["buys"], False, False, False)[-1] - 1e5
    assert got == pytest.approx(want, abs=.01)
    from_open = paper_bench.index_path(st, b, d, store["buys"], False, False, True)[-1] - 1e5
    assert from_open != pytest.approx(got, abs=.01)
    half = learn(st, b, beta=.5, at_open=False)
    assert paper_bench.index_path(st, b, d, half["buys"], True, False, False)[-1] - 1e5 == pytest.approx(want / 2, abs=.01)
    assert paper_bench.index_path(st, b, d, store["buys"], False, True, False)[-1] - 1e5 < got


def test_split_keeps_the_fraction_sold_right():
    b = bars(flat=True)
    st = account([fill(1, "AAPL", "buy", 10, 100.), fill(6, "AAPL", "sell", 20, 50., "a")],
                 dividends=[{"date": DAYS[3].date().isoformat(), "ticker": "AAPL", "kind": "split", "ratio": 2}])
    path = paper_bench.index_path(st, b, [d.date() for d in DAYS], learn(st, b)["buys"], False, False, False)
    assert path[-1] == pytest.approx(1e5)


def test_account_is_rebuilt_from_the_engines_own_fills():
    b = bars(11)
    st = paper.new_state(datetime(2027, 1, 3, tzinfo=UTC))
    b.frames["AAPL"].loc[DAYS[8], "Dividends"] = .8
    mk = lambda i, d, t, side, n, **k: {"id": i, "t": f"{DAYS[d].date()}T00:30:00Z", "type": side, "side": side, "ticker": t,
                                        "shares": n, "stop": 50. if side == "buy" else None, "days": 1, **k}
    es = [mk(1, 1, "0700.HK", "buy", 200), mk(2, 2, "AAPL", "buy", 20), mk(3, 12, "0700.HK", "sell", 100)]
    final, _ = paper.advance(st, es, b, NOW)
    store = learn(final, b)
    assert all(v["at_open"] for v in store["buys"].values())
    cal = [d.date() for d in DAYS[:-1]]
    eq = paper_bench.account_path(final, b, cal)[-1]
    want = final["cash"] + sum(p["shares"] * b.last_close(t, cal[-1])[0] * (7.8 if t == "AAPL" else 1) for t, p in final["positions"].items())
    assert len(final["fills"]) == 3 and eq == pytest.approx(want, abs=.5)
    r = paper_bench.compare(final, b, store, NOW)
    x = r["main"]
    assert x["timing"] + x["calm"] + x["choice"] == pytest.approx(r["account"] - r["half_half"], abs=.03)
    assert x["lo"] < x["choice"] < x["hi"]


def test_own_benchmark_is_the_same_one_the_page_shows(monkeypatch):
    b = bars(12)
    b.frames["SPY"].loc[DAYS[20], "Dividends"] = 1.5
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW
    monkeypatch.setattr(paper, "datetime", Clock)
    st = account([])
    late = [(d.date(), ["hk", "us"]) for d in DAYS]
    assert paper_bench.half_half(st, b, DAYS[-1].date(), late) == pytest.approx(paper.benchmark(st, b), abs=.01)


def test_beta_uses_only_earlier_sessions_and_a_failed_download_is_not_a_beta():
    idx = pd.bdate_range("2026-01-01", periods=200)
    r = np.random.default_rng(1).normal(0, .01, 200)
    f = lambda x: pd.DataFrame({"Close": 100 * np.cumprod(1 + x), "Dividends": 0.}, idx)
    b = paper.Bars({"AAPL": f(1.5 * r), "^GSPC": f(r)})
    day = idx[150].date()
    first = paper_bench.beta(b, "AAPL", "us", day)
    assert first == pytest.approx(1.5, abs=.001)
    b.frames["AAPL"].iloc[150:, 0] *= 9
    assert paper_bench.beta(b, "AAPL", "us", day) == first
    assert paper_bench.beta(b, "AAPL", "us", idx[40].date()) == 1.0
    st, store = account([fill(1, "AAPL", "buy", 1, 100.)]), {}
    paper_bench.learn_buys(store, st, bars(), download=lambda *a: paper.Bars({}))
    assert store["buys"] == {} and paper_bench.compare(st, bars(), store, NOW) is None


def test_the_engines_note_decides_whether_a_buy_was_at_the_open():
    b = bars(flat=True)                              # price equals the open either way
    f = fill(1, "AAPL", "buy", 1, 100.)
    st = account([f])
    st["positions"] = {"AAPL": {"opened": f["date"], "entry_at_open": False}}
    assert paper_bench._at_open(st, b, f, "us") is False
    st["positions"] = {}
    assert paper_bench._at_open(st, b, f, "us") is True


def test_index_fund_pays_no_stamp_duty():
    assert paper.fee("hk", "buy", 1000, 20000) - paper_bench.fund_fee("hk", "buy", 1000, 20000) == pytest.approx(20)
    assert paper_bench.fund_fee("us", "sell", 5, 2500) == paper.fee("us", "sell", 5, 2500)


# ---------------------------------------------------------------- part 4
def test_picks_enter_at_the_first_open_after_publication_and_count_each_session_once():
    p = world(2, n=60)
    p.close["^I"] = 100.; p.open["^I"] = 100.; p.high["^I"] = 100.; p.low["^I"] = 100.; p.volume["^I"] = 1.
    idx, names = p.close.index, [f"S{i:02d}" for i in range(40)]
    call = lambda i, hhmm, **k: {"logged": f"{idx[i].date()} {hhmm}", "picks": ["S00", "S01"], "universe": names, **k}
    log = {"a": call(10, "17:30"), "b": call(11, "08:30"), "c": call(20, "17:30", picks=[]), "d": call(58, "17:30"),
           "old": call(2, "17:30"), "legacy": {"picks": ["S00"]}}
    r = measure.pick_record(p, log, "picks", "^I", "hk", idx[5].date())
    assert (r["calls"], r["pending"], r["no_picks"], r["sessions"]) == (2, 1, 1, 5)     # a and b share the same five sessions
    px = [(p.close[t].iloc[15] / p.open[t].iloc[11], p.open[t].iloc[11], p.close[t].iloc[15]) for t in ("S00", "S01")]
    want = np.mean([g - 1 - measure.side_cost("hk", "buy", a) - g * measure.side_cost("hk", "sell", z) for g, a, z in px])
    assert r["net"]["mean"] == pytest.approx(want * 100, abs=.006) and r["vs_index"]["mean"] == r["net"]["mean"]
    p.open.iloc[11, 5] = np.nan                      # one stock of the frozen list has no opening price
    assert measure.pick_record(p, log, "picks", "^I", "hk", idx[5].date())["missing"] == 2


def test_only_the_plan_update_starts_the_sample(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "DATA", tmp_path)
    assert measure.started("hk") is None and measure.pick_records(None, "^I", "hk", "") is None
    assert not list(tmp_path.iterdir())
    assert measure.start_now("hk", date(2027, 1, 4)) == date(2027, 1, 4)
    assert measure.start_now("hk", date(2027, 2, 4)) == date(2027, 1, 4) == measure.started("hk")


# ---------------------------------------------------------------- the page
@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js required for dashboard check")
def test_page_shows_the_new_figures_and_stays_silent_without_them():
    html = (Path(__file__).resolve().parents[1] / "docs" / "index.html").read_text(encoding="utf-8")
    cut = lambda a, b: a + html.split(a, 1)[1].split(b, 1)[0]
    b = ct_bars(4)
    log = us_log(b)
    store = scored(b, log)
    daily = plans_daily.build_view(log, store, {"hk": date(2027, 1, 4), "us": date(2027, 1, 4)}, NOW)
    st = account([fill(1, "AAPL", "buy", 10, 90.)])
    matched = paper_bench.compare(st, b, learn(st, b), NOW)
    js = """const num=(v,d)=>v==null?"–":Number(v).toFixed(d),cls=()=>"",esc=x=>String(x),pct=(v,d)=>(v*100).toFixed(d)+"%",ap=pct,els={},$=k=>els[k]??=({});
""" + cut("function renderMatched", "// the success rule") + cut("function planDailyRows", "function checkNote") + f"""
renderMatched(null); if(!els.pmatched.hidden)throw Error("empty");
renderMatched({json.dumps(matched)});
if(els.pmatched.hidden||!els.pmatched.innerHTML.includes("樣本唔夠")||/undefined|NaN/.test(els.pmatched.innerHTML))throw Error(els.pmatched.innerHTML);
const h=planDailyRows({json.dumps(daily)});
if(!h.includes("30/120")||!h.includes("Newey-West")||!h.includes("唔睇位照買")||/undefined|NaN/.test(h))throw Error(h);"""
    subprocess.run(["node", "-e", js], check=True, capture_output=True, text=True)


def _ct_fixture(values, index_reg=0., index_open=0., m="hk"):
    """Synthetic first 120 complete dates; two final plans/date and one session/path."""
    log, paths, sessions = {m: {}}, {}, []
    start = date(2027, 1, 4)
    for i, v in enumerate(values):
        day = (start + timedelta(days=i)).isoformat()
        session = (start + timedelta(days=i + 1)).isoformat()
        sessions.append(session)
        e = {"plans": []}
        if m == "hk":
            e["cohort"] = "hk_grid_v1"
        log[m][day] = e
        for ticker in ("A", "B"):
            e["plans"].append({"t": ticker, "out": {"status": "done", "final": True,
                               "why": "到期", "net": v, "idx": index_reg}})
            paths[f"{day}|{ticker}"] = {session: [v, index_reg, index_open]}
    return log, {m: {"sessions": sessions, "plans": paths}}, start


def test_ct_constant_zero_variance_and_unrounded_mean():
    for m in ("hk", "us"):
        log, store, start = _ct_fixture([.015] * 120, m=m)
        frozen = copy.deepcopy((log, store))
        s = plans_daily.summarise(log, store, m, start)
        assert s["signal_days"] == 120 and s["done"] == 240 and s["sessions"] == 120
        assert all(s[k]["t"] is None and s[k]["t_nw"] is None for k in ("net", "excess", "excess_open"))
        assert not plans_daily.verdict(s)["pass"] and (log, store) == frozen
        log, store, start = _ct_fixture([.0000039, .0000041] * 60, m=m)
        s = plans_daily.summarise(log, store, m, start)
        assert s["net"]["mean"] == 0.0 and 0 < s["net"]["raw_mean"] < .000005
        assert plans_daily.verdict(s)["pass"]
        for k in ("net", "excess", "excess_open"):
            wrong = {**s, k: {**s[k], "t": 1.999999999}}
            assert not plans_daily.verdict(wrong)["pass"]
        missing = {**s, "net": {k:v for k,v in s["net"].items() if k != "raw_mean"}}
        assert not plans_daily.verdict(missing)["pass"]


def test_ct_near_constant_and_missing_path_fail_closed():
    vals = [.015, np.nextafter(.015, 1.)] * 60
    p = plans_daily._plan_portfolio_t(vals)
    assert np.isfinite(p["t"]) and p["t"] > 0
    assert plans_daily._plan_portfolio_t([float("nan"), .01, .02])["t"] is None
    log, store, start = _ct_fixture([.014, .016] * 60)
    first_key = next(iter(store["hk"]["plans"]))
    del store["hk"]["plans"][first_key]
    s = plans_daily.summarise(log, store, "hk", start)
    assert s["signal_days"] == 0 and plans_daily.verdict(s) is None


def test_ct_both_matched_benchmarks_must_pass_and_frozen_verdict_stays():
    log, store, start = _ct_fixture([.014, .016] * 60, index_open=.02)
    s = plans_daily.summarise(log, store, "hk", start)
    assert s["net"]["t"] >= 2 and s["excess"]["t"] >= 2 and s["excess_open"]["raw_mean"] < 0
    assert not plans_daily.verdict(s)["pass"]
    old = {"taken": "then", "pass": False, "net": {"mean": .01, "t": 2.1, "t_nw": 2.1}}
    store["verdict"] = {"hk_ct_v1": copy.deepcopy(old)}
    v = plans_daily.build_view(log, store, {"hk": start}, NOW)
    assert v["markets"]["hk_ct_v1"]["verdict"] == old
    assert store["verdict"]["hk_ct_v1"] == old
