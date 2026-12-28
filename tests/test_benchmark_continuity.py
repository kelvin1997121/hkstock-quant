import json
from dataclasses import replace
import pandas as pd
import pytest
from hkstock import data, pipeline, quality
from hkstock.universe import HK, US
from tests.test_core import synthetic_prices


def small(m):
    return replace(m,themes={'test':dict(list(m.names().items())[:12])})


def panel(m):
    tick = tuple(list(m.names())[:12]) + (m.index,)
    p = synthetic_prices(n_days=80, tickers=tick)
    dates = pd.bdate_range(end="2026-12-23", periods=80)
    for f in (p.close, p.high, p.low, p.volume):
        f.index = dates
    # Real calendar holidays, not merely weekday rows
    dates = [d for d in dates if not data.market_days.is_holiday(m.key, d.date())]
    return data.Prices(*(getattr(p,k).loc[dates] for k in ("close","high","low","volume")))


def as_download(p):
    return pd.concat({k.title():getattr(p,k) for k in ("close","high","low","volume")},axis=1)


def test_actual_loader_restores_pinned_hk_close_and_keeps_observed_equities(monkeypatch):
    p = panel(HK)
    day = pd.Timestamp("2026-12-22")
    for f in (p.close,p.high,p.low,p.volume):
        f.at[day,HK.index] = float("nan")
    p.close.at[pd.Timestamp("2026-12-23"),HK.index] = 22593.4902
    p.close.iloc[-3,p.close.columns.get_loc(HK.index)] = 22214.8
    original = p.close.loc[day].copy()
    raw = as_download(p)
    monkeypatch.setattr(data,"_download",lambda *args,**kw:raw)
    got,_ = data.load(small(HK))
    assert got.close.at[day,HK.index] == pytest.approx(22230.6797)
    assert got.close[HK.index].pct_change().iloc[-1] == pytest.approx(.016320254,abs=1e-6)
    assert pd.isna(got.high.at[day,HK.index])  # no invented OHLC
    assert got.close.loc[day,original.dropna().index].equals(original.dropna())
    assert "b7e362a" in got.benchmark_recovery["2026-12-22"]["source"]


def test_complete_missing_us_session_blocks_loader_and_publication(monkeypatch,tmp_path):
    p = panel(US); day=pd.Timestamp("2026-12-22")
    p = data.Prices(*(getattr(p,k).drop(day) for k in ("close","high","low","volume")))
    raw=as_download(p)
    monkeypatch.setattr(data,"_download",lambda *args,**kw: pd.DataFrame() if kw else raw)
    monkeypatch.setattr(data,"DOCS",tmp_path)
    doc=tmp_path/US.out;doc.write_text('{"previous":"valid"}')
    with pytest.raises(RuntimeError,match="not fabricating history"):
        pipeline.run(small(US),use_news=False,use_ai=False)
    assert doc.read_text()=='{"previous":"valid"}'


def test_expected_calendar_interior_gap_not_holiday_or_today():
    index=pd.DatetimeIndex(["2026-12-23","2026-12-28","2026-12-30"])
    for m in ("hk","us"):
        # Christmas/weekend excluded, Christmas Eve half-session required and Dec29 required.
        assert [str(d.date()) for d in data.expected_gaps(index,m)]==["2026-12-24","2026-12-29"]
        assert not data.expected_gaps(pd.DatetimeIndex(["2026-12-23","2026-12-24"]),m)


def test_prior_known_day_disappearing_is_rejected_even_before_calendar_start():
    p=synthetic_prices(n_days=70); day=p.close.index[5]
    prev={"market":{"index":[[day.date().isoformat(),100.0]]}}
    p=data.Prices(*(getattr(p,k).drop(day) for k in ("close","high","low","volume")))
    assert quality.continuity_problems(p,"^IDX",prev)


def test_paper_does_not_reclassify_confirmed_session_as_holiday():
    from datetime import datetime,timezone
    from hkstock import paper
    state=paper.new_state(datetime(2026,12,22,0,tzinfo=timezone.utc))
    before=json.dumps(state,sort_keys=True)
    with pytest.raises(RuntimeError,match="confirmed trading session"):
        paper.advance(state,[],paper.Bars({}),datetime(2026,12,28,0,tzinfo=timezone.utc))
    assert json.dumps(state,sort_keys=True)==before


def test_plans_do_not_score_across_confirmed_missing_index_session():
    from datetime import datetime,timezone
    from hkstock import paper,plans
    day=pd.Timestamp("2026-12-23")
    frame=pd.DataFrame({"Open":[100],"High":[101],"Low":[99],"Close":[100]},index=[day])
    bars=paper.Bars({"^HSI":frame,"0700.HK":frame})
    log={"hk":{"2026-12-21":{"plans":[{"t":"0700.HK"}]}}}
    assert not plans.score(log,"hk",datetime(2026,12,23,12,tzinfo=timezone.utc),download=lambda *args:bars)
    assert "out" not in log["hk"]["2026-12-21"]["plans"][0]
    assert "hk" not in log.get("evaluated",{})

def test_degraded_previous_session_cannot_lower_declared_universe_floor(monkeypatch):
    p = panel(HK)
    for day in ("2026-12-21","2026-12-22"):
        for f in (p.close,p.high,p.low,p.volume):
            f.loc[day,list(HK.names())[2:12]] = float("nan")
    p.close.loc["2026-12-22",HK.index] = float("nan")
    monkeypatch.setattr(data,"_download",lambda *a,**kw:pytest.fail("no whole-market retry"))
    with pytest.raises(RuntimeError,match="2/10"):
        data.recover_benchmark(p,small(HK),"5y")


def test_previous_latest_missing_at_end_fails_continuity():
    p=synthetic_prices(n_days=70)
    day=p.close.index[-1].date().isoformat()
    p=data.Prices(*(getattr(p,k).iloc[:-1] for k in ("close","high","low","volume")))
    prev={"asof":day,"market":{"index":[[day,100]]}}
    assert quality.continuity_problems(p,"^IDX",prev)


def test_completed_current_session_missing_fails_workflow(monkeypatch,tmp_path):
    from datetime import datetime,timezone
    p=panel(HK); p=data.Prices(*(getattr(p,k).iloc[:-1] for k in ("close","high","low","volume")))
    monkeypatch.setattr(data,"now_hkt",lambda:datetime(2026,12,23,10,tzinfo=timezone.utc))
    monkeypatch.setattr(data,"load",lambda *a:(p,pd.DataFrame()))
    monkeypatch.setattr(data,"DOCS",tmp_path)
    with pytest.raises(RuntimeError,match="completed session 2026-12-23 missing"):
        pipeline.run(small(HK),use_news=False,use_ai=False)


def full_panel(m, end="2026-12-23"):
    tick = tuple(m.names()) + (m.index,)
    dates = pd.bdate_range(end=end, periods=85)
    dates = [d for d in dates if not data.market_days.is_holiday(m.key, d.date())]
    import numpy as np
    close = pd.DataFrame(np.tile(np.arange(len(dates), dtype=float)[:, None] + 100,
                                 (1, len(tick))), index=dates, columns=tick)
    return data.Prices(close, close + 1, close - 1,
                       pd.DataFrame(1000., index=dates, columns=tick))


@pytest.mark.parametrize("m", [HK, US], ids=["hk", "us"])
def test_interior_equity_panel_missing_despite_valid_benchmark(monkeypatch, m):
    p = full_panel(m)
    day = pd.Timestamp("2026-12-22")
    for f in (p.close, p.high, p.low, p.volume):
        f.loc[day, list(m.names())] = float("nan")
    raw = as_download(p)
    monkeypatch.setattr(data, "_download", lambda *a, **kw: raw)
    with pytest.raises(RuntimeError, match="interior equity session 2026-12-22"):
        data.load(m)


def test_interior_partial_panel_rejected_despite_valid_benchmark(monkeypatch):
    p = full_panel(HK)
    day = pd.Timestamp("2026-12-22")
    for f in (p.close, p.high, p.low, p.volume):
        f.loc[day, list(HK.names())[29:]] = float("nan")
    monkeypatch.setattr(data, "_download", lambda *a, **kw: as_download(p))
    with pytest.raises(RuntimeError, match="29/64"):
        data.load(HK)


def test_normal_individual_suspension_and_listing_edges_allowed(monkeypatch):
    p = full_panel(HK)
    names = list(HK.names())
    day = pd.Timestamp("2026-12-22")
    for f in (p.close, p.high, p.low, p.volume):
        f.loc[day, names[0]] = float("nan")  # isolated suspension
        f.loc[f.index[:8], names[1]] = float("nan")  # listing later
        f.loc[f.index[-8:], names[2]] = float("nan")  # no recent bars
        f.loc[f.index[10:25], names[3]] = float("nan")  # extended suspension
    monkeypatch.setattr(data, "_download", lambda *a, **kw: as_download(p))
    got, _ = data.load(HK)
    assert not got.valid_bars().at[day, names[0]]
    assert got.valid_bars().at[day, names[4]]


def test_interior_equity_gate_does_not_expand_to_unmaintained_calendar(monkeypatch):
    p = full_panel(HK)
    for f in (p.close, p.high, p.low, p.volume):
        f.index = f.index - pd.DateOffset(years=2)
    day = p.close.index[-2]
    for f in (p.close, p.high, p.low, p.volume):
        f.loc[day, list(HK.names())] = float("nan")
    monkeypatch.setattr(data, "_download", lambda *a, **kw: as_download(p))
    got, _ = data.load(HK)
    assert not got.valid_bars().loc[day, list(HK.names())].any()


def test_interior_equity_gap_blocks_pipeline_without_overwriting_publication(monkeypatch, tmp_path):
    p = full_panel(HK)
    for f in (p.close, p.high, p.low, p.volume):
        f.loc["2026-12-22", list(HK.names())] = float("nan")
    monkeypatch.setattr(data, "_download", lambda *a, **kw: as_download(p))
    monkeypatch.setattr(data, "DOCS", tmp_path)
    doc = tmp_path / HK.out
    doc.write_text('{"previous":"valid"}')
    with pytest.raises(RuntimeError, match="interior equity session 2026-12-22"):
        pipeline.run(HK, use_news=False, use_ai=False)
    assert doc.read_text() == '{"previous":"valid"}'


def test_interior_gate_does_not_infer_missing_panel_from_insufficient_cohort(monkeypatch):
    p = full_panel(HK)
    names = list(HK.names())[:20]  # less than half of declared 80
    cols = names + [HK.index]
    p = data.Prices(*(getattr(p, k)[cols].copy() for k in ("close", "high", "low", "volume")))
    day = pd.Timestamp("2026-12-22")
    for f in (p.close, p.high, p.low, p.volume):
        f.loc[day, names] = float("nan")
    monkeypatch.setattr(data, "_download", lambda *a, **kw: as_download(p))
    got, _ = data.load(HK)
    assert not got.valid_bars().loc[day, names].any()


def test_interior_gate_accepts_80pct_and_ignores_unfinished_latest_row(monkeypatch):
    p = full_panel(HK)
    names = list(HK.names())
    day = pd.Timestamp("2026-12-21")  # following session full; denominator is all 80
    for f in (p.close, p.high, p.low, p.volume):
        f.loc[day, names[64:]] = float("nan")
        f.loc[p.close.index[-1], names[20:]] = float("nan")
    monkeypatch.setattr(data, "_download", lambda *a, **kw: as_download(p))
    got, _ = data.load(HK)
    assert int(got.valid_bars().loc[day, names].sum()) == 64
    # Latest row deliberately not in the interior gate; current quality gate handles it.
    assert int(got.valid_bars().iloc[-1][names].sum()) == 20


def half_day_panel(m, day, prices=True):
    """As Yahoo reports a Hong Kong half day: the close in all four prices and no volume."""
    p = full_panel(m, "2026-12-30")
    names, day = list(m.names()), pd.Timestamp(day)
    for f in (p.high, p.low, p.close):
        f.loc[day, names] = p.close.loc[day, names].to_numpy() if prices else float("nan")
    p.volume.loc[day, names] = 0.0
    return p


def test_hong_kong_half_day_without_volume_is_accepted_but_stays_unobserved(monkeypatch):
    p = half_day_panel(HK, "2026-12-24")
    monkeypatch.setattr(data, "_download", lambda *a, **kw: as_download(p))
    got, _ = data.load(HK)
    names = list(HK.names())
    assert got.close.loc["2026-12-24", names].equals(p.close.loc["2026-12-24", names])
    assert not got.valid_bars().loc["2026-12-24", names].any()      # no signal and no outcome rests on it
    assert got.valid_bars().loc["2026-12-23", names].all()


@pytest.mark.parametrize("m,day,prices", [
    (HK, "2026-12-24", False),      # a half day without prices
    (HK, "2026-12-22", True),       # a full day without volume
    (US, "2026-12-24", True),       # New York's half days do have volume at Yahoo
], ids=["hk-half-no-price", "hk-full-no-volume", "us-half-no-volume"])
def test_other_days_without_genuine_bars_are_still_refused(monkeypatch, m, day, prices):
    p = half_day_panel(m, day, prices)
    monkeypatch.setattr(data, "_download", lambda *a, **kw: as_download(p))
    with pytest.raises(RuntimeError, match=f"interior equity session {day}"):
        data.load(m)
