"""Date-specific breadth: unobserved prices retain display but get no vote."""

from dataclasses import replace
from datetime import datetime, time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from hkstock import data, flows, indicators, pipeline, regime, tracking
from hkstock.data import Prices
from hkstock.universe import HK, US
from tests.test_benchmark_continuity import as_download, half_day_panel

STOCKS = ["AAA", "BBB", "CCC", "DDD"]


def fixture(market=US):
    m = replace(market, themes={"test": {t: t for t in STOCKS + ["MISSING"]}},
                benchmarks={market.index: market.index_name}, context={}, extras={},
                flow_etfs={}, tech_themes=("test",))
    idx = pd.bdate_range(end="2026-12-30", periods=280)
    cols = STOCKS + [m.index]
    close = pd.DataFrame(10., index=idx, columns=cols)
    close[m.index] = np.linspace(90, 120, len(idx))
    close.loc[idx[-1], STOCKS] = [12., 9., 20., 10.]
    return m, Prices(close, close + .1, close - .1,
                     pd.DataFrame(1000., index=idx, columns=cols))


def measure(m, p):
    f = indicators.features(p)
    return f, regime.inputs(p, f, pd.DataFrame(), pd.Series(dtype=float), STOCKS, m), flows.theme_flows(f, p, m)


@pytest.mark.parametrize("market", [HK, US], ids=["HK", "US"])
@pytest.mark.parametrize("volume", [0., np.nan])
def test_real_loader_retains_price_only_but_excludes_breadth_vote(monkeypatch, market, volume):
    m, p = fixture(market)
    day = p.close.index[-1]
    p.volume.at[day, "CCC"] = volume
    raw = as_download(p)
    monkeypatch.setattr(data, "_download", lambda *a, **kw: raw.copy())
    got, _ = data.load(m)
    assert got.close.at[day, "CCC"] == 20.
    assert not got.valid_bars().at[day, "CCC"]
    original = {key: getattr(got, key).copy() for key in ("close", "high", "low", "volume")}
    f, x, tf = measure(m, got)
    row = x.iloc[-1]
    assert row["breadth20"] == pytest.approx(1/3)
    assert row["breadth50"] == pytest.approx(1/3)
    assert row["breadth20_eligible"] == row["breadth50_eligible"] == row["breadth_observed"] == 3
    assert row["breadth_available"] == 4 and row["breadth_declared"] == 5
    assert row["breadth20_up"] == row["breadth50_up"] == 1
    th = tf.loc["test"]
    assert th["up_share"] == pytest.approx(1/3)
    assert th["up_count"] == 1 and th["up_eligible"] == th["observed_members"] == 3
    assert th["members"] == 4 and th["declared_members"] == 5
    # Nontrading datum is still available in reference features; this scope
    # is the same-session breadth vote, not a change to price history or plans.
    assert f["ret1"].at[day, "CCC"] == pytest.approx(1.)
    for key, frame in original.items():
        assert_frame_equal(getattr(got, key), frame, check_exact=True)
    out = pipeline._clean(pipeline.theme_table(tf, {}))[0]
    assert out["up_share"] == pytest.approx(.3333) and out["up_eligible"] == 3


def test_missing_features_and_current_observation_each_limit_denominator():
    m, p = fixture()
    day = p.close.index[-1]
    p.volume.at[day, "CCC"] = 0
    f = indicators.features(p)
    f["ma20"].at[day, "AAA"] = np.nan
    f["ma50"].at[day, "BBB"] = np.inf
    f["ret1"].at[day, "DDD"] = np.nan
    x = regime.inputs(p, f, pd.DataFrame(), pd.Series(dtype=float), STOCKS, m).iloc[-1]
    assert x["breadth20_eligible"] == x["breadth50_eligible"] == 2
    assert x["breadth20"] == 0 and x["breadth50"] == .5
    th = flows.theme_flows(f, p, m).loc["test"]
    assert th["observed_members"] == 3 and th["up_eligible"] == 2
    assert th["up_share"] == .5


def test_zero_eligible_is_missing_evidence_not_bearish_vote():
    m, p = fixture()
    day = p.close.index[-1]
    p.volume.loc[day, STOCKS] = 0
    f, x, tf = measure(m, p)
    assert pd.isna(x["breadth20"].iloc[-1]) and pd.isna(x["breadth50"].iloc[-1])
    assert x["breadth20_eligible"].iloc[-1] == x["breadth50_eligible"].iloc[-1] == 0
    c = regime.components(x, m)
    assert pd.isna(c["breadth"].iloc[-1])
    expected_score = regime.score(c.drop(columns="breadth"), m)
    assert regime.score(c, m).iloc[-1] == pytest.approx(expected_score.iloc[-1])
    r = regime.explain(x.iloc[-1], c.iloc[-1], regime.score(c,m).iloc[-1], m)
    assert not any(e["key"] == "breadth" for e in r["evidence"])
    assert r["breadth_coverage"]["ma20"]["eligible"] == 0
    assert r["breadth_coverage"]["ma20"]["share"] is None
    th = tf.loc["test"]
    assert pd.isna(th["up_share"]) and th["up_eligible"] == th["up_count"] == 0
    assert pipeline._clean(pipeline.theme_table(tf, {}))[0]["up_share"] is None


def test_fully_traded_numeric_parity_and_historical_row_uses_its_own_mask():
    m, p = fixture()
    f, x, tf = measure(m, p)
    for n in (20, 50):
        ma = f[f"ma{n}"][STOCKS]
        legacy = (p.close[STOCKS] > ma).where(ma.notna()).mean(axis=1)
        pd.testing.assert_series_equal(x[f"breadth{n}"], legacy.astype(float).rename(f"breadth{n}"), check_exact=True)
    assert tf.loc["test", "up_share"] == pytest.approx(float((f["ret1"][STOCKS].iloc[-1] > 0).mean()))
    d = p.close.index
    p.volume.at[d[-2], "CCC"] = 0  # resumes on last day
    p.volume.at[d[-1], "AAA"] = 0  # latest day has different non-trader
    f, x, tf = measure(m, p)
    # Prefix rebuild and full-window historical views match, not gated by latest day's status.
    prefix = Prices(*(getattr(p,k).iloc[:-1] for k in ("close","high","low","volume")))
    f0,x0,tf0 = measure(m, prefix)
    assert_frame_equal(x.iloc[:-1],x0,check_exact=True)
    historical = flows.theme_flows(f,p,m,i=-2)
    assert historical.loc["test","up_eligible"] == tf0.loc["test","up_eligible"] == 3
    assert historical.loc["test","up_share"] == tf0.loc["test","up_share"]
    assert x["breadth20_eligible"].iloc[-2:].tolist() == [3,3]
    assert x["breadth20_up"].iloc[-2:].tolist() == [0,1]


def test_halfday_continuity_and_next_session_preserved(monkeypatch):
    p = half_day_panel(HK,"2026-12-24")
    day = pd.Timestamp("2026-12-24")
    cols = list(HK.names())
    raw = as_download(p)
    monkeypatch.setattr(data,"_download",lambda *a,**kw:raw.copy())
    got,_ = data.load(HK)
    assert got.close.loc[day,cols].notna().all()  # source continuity accepted
    assert not got.valid_bars().loc[day,cols].any()
    f = indicators.features(got)
    x = regime.inputs(got,f,pd.DataFrame(),pd.Series(dtype=float),cols,HK)
    assert x.at[day,"breadth_observed"] == 0
    assert pd.isna(x.at[day,"breadth20"])
    assert x.at[pd.Timestamp("2026-12-28"),"breadth_observed"] == len(cols)
    half_i = got.close.index.get_loc(day) - len(got.close)
    th = flows.theme_flows(f,got,HK,i=half_i)
    assert th["up_share"].isna().all() and th["up_eligible"].eq(0).all()


def test_native_pipeline_counts_and_frozen_daily_signal(monkeypatch,tmp_path):
    m,p = fixture()
    # Real quality gate requires at least twenty names and 80% declared coverage.
    extra = {f"MORE{i:02}": f"MORE{i:02}" for i in range(21)}
    m = replace(m, themes={**m.themes, "other": extra})
    for key in ("close", "high", "low", "volume"):
        frame = getattr(p,key)
        for ticker in extra:
            frame[ticker] = frame["DDD"]
    day = p.close.index[-1]
    p.volume.at[day,"CCC"] = 0
    monkeypatch.setattr(data,"load",lambda _: (p,pd.DataFrame()))
    monkeypatch.setattr(data,"now_hkt",lambda:datetime.combine(day.date(),time(17),ZoneInfo(m.tz)).astimezone(data.HKT))
    monkeypatch.setattr(data,"DOCS",tmp_path/"docs")
    monkeypatch.setattr(tracking,"DATA",tmp_path/"data")
    monkeypatch.setattr(pipeline,"_fundamentals",lambda *a,**kw:{})
    monkeypatch.setattr(pipeline.events,"calendar",lambda *a,**kw:{})
    monkeypatch.setattr(pipeline.flows,"insider_buys",lambda *a,**kw:[])
    tracking.record(day.strftime("%Y-%m-%d"),{"score":-123,"label":"first"},["AAA"],["BBB"],m.suffix)
    signal_path = tracking._log(m.suffix)
    first = signal_path.read_bytes()
    out = pipeline.run(m,use_news=False,use_ai=False,save=True)
    assert signal_path.read_bytes() == first
    assert out["stocks"]["CCC"]["close"] == 20 and out["stocks"]["CCC"]["stale"]
    assert out["stocks"]["CCC"]["short_score"] is None and out["stocks"]["CCC"]["long_score"] is None
    assert out["regime"]["breadth_coverage"]["ma20"] == {"up":1, "eligible":24, "share":.0417}
    assert next(t for t in out["themes"] if t["theme"] == "test")["up_eligible"] == 3
    ev = next(e for e in out["regime"]["evidence"] if e["key"] == "breadth")
    assert "1/24" in ev["text"] and "24/26" in ev["text"]
