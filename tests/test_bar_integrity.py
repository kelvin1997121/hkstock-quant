"""Offline adjusted-price integrity: raw invalid fields cannot leak through a resumed bar."""
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from hkstock import data, indicators, scoring
from hkstock.universe import HK, US
from tests.test_core import synthetic_prices
from tests.test_benchmark_continuity import half_day_panel, as_download


def test_observation_requires_close_inside_complete_positive_finite_range():
    p = synthetic_prices(n_days=15, tickers=('S',))
    d = p.close.index
    # Endpoint equality and a genuinely flat traded bar are allowed.
    p.close.loc[d[0], 'S'] = p.high.loc[d[0], 'S']
    p.close.loc[d[1], 'S'] = p.low.loc[d[1], 'S']
    p.high.loc[d[2], 'S'] = p.low.loc[d[2], 'S'] = p.close.loc[d[2], 'S']
    p.close.loc[d[3], 'S'] = p.high.loc[d[3], 'S'] + 1
    p.close.loc[d[4], 'S'] = p.low.loc[d[4], 'S'] / 2
    p.high.loc[d[5], 'S'] = p.low.loc[d[5], 'S'] / 2
    p.high.loc[d[6], 'S'] = np.nan
    p.close.loc[d[7], 'S'] = np.inf
    p.low.loc[d[8], 'S'] = 0
    p.volume.loc[d[9:], 'S'] = [0, np.nan, -1, np.inf, 0, 1]
    assert p.observed_bars()['S'].tolist() == [True] * 3 + [False] * 11 + [True]
    assert p.valid_bars().equals(p.observed_bars())


@pytest.fixture
def raw_fixture(monkeypatch):
    m = replace(US, themes={'test': dict(list(US.names().items())[:25])},
                benchmarks={US.index: US.index_name}, context={}, extras={}, flow_etfs={},
                tech_themes=('test',))
    cols = list(m.names())
    p = synthetic_prices(n_days=321, tickers=tuple(cols + [m.index]), seed=99)
    raw = as_download(p)
    def load(frame):
        monkeypatch.setattr(data, '_download', lambda ts, *a, **kw: frame.copy() if ts else pd.DataFrame())
        return data.load(m)[0]
    return m, cols, p, raw, load


def _scores(p, cols):
    f = indicators.features(p)
    return f, scoring.short_score(f, cols, p.valid_bars()[cols]), scoring.long_score(f, cols, p.valid_bars()[cols])


def test_malformed_rows_are_identical_to_absence_even_after_resume(raw_fixture, capsys):
    m, cols, p, raw, load = raw_fixture
    bad = raw.copy()
    absent = raw.copy()
    day, resumed = raw.index[-6:-4]
    for t in cols[:2]:
        absent.loc[day, pd.IndexSlice[:, t]] = np.nan
    bad.loc[day, ('Close', cols[0])] *= 10  # outside [Low, High]
    bad.loc[day, ('Close', cols[1])] *= 10  # partial high missing
    bad.loc[day, ('High', cols[1])] = np.nan
    expected, got = load(absent), load(bad)
    output = capsys.readouterr().out
    assert 'quarantined 2 malformed/partial equity bars' in output  # not price-only/no-trade
    assert not got.valid_bars().loc[day, cols[:2]].any()
    assert got.valid_bars().loc[resumed, cols[:2]].all()
    assert (got.volume.loc[day, cols[:2]] == 0).all()
    for k in ('close', 'high', 'low', 'volume'):
        assert_frame_equal(getattr(got, k), getattr(expected, k), check_exact=True)
    assert_frame_equal(got.valid_bars(), expected.valid_bars(), check_exact=True)
    fg, sg, lg = _scores(got, cols)
    fe, se, le = _scores(expected, cols)
    for k in fg:
        assert_frame_equal(fg[k], fe[k], check_exact=True)
    assert_frame_equal(sg, se, check_exact=True)
    assert_frame_equal(lg, le, check_exact=True)
    assert sg.loc[day, cols[:2]].isna().all()
    assert lg.loc[day, cols[:2]].isna().all()
    assert sg.loc[resumed, cols[:2]].notna().all()
    assert lg.loc[resumed, cols[:2]].notna().all()


def test_five_day_fill_does_not_reset_on_invalid_quotes_or_edit_benchmark(raw_fixture):
    m, cols, p, raw, load = raw_fixture
    bad = raw.copy()
    t = cols[0]
    days = bad.index[-10:-3]
    # Bad price every day cannot reset the established five-day fallback limit.
    bad.loc[days, ('Close', t)] *= 10
    bad.loc[days, ('Volume', t)] = 0
    # Benchmarks can be close-only; preserve raw close and missing high/low unchanged.
    day = days[0]
    bad.loc[day, ('High', m.index)] = np.nan
    bad.loc[day, ('Low', m.index)] = np.nan
    got = load(bad)
    assert got.close.loc[days[:5], t].eq(got.close.loc[bad.index[-11], t]).all()
    assert got.close.loc[days[5:], t].isna().all()
    assert not got.valid_bars().loc[days,t].any()
    assert got.valid_bars().loc[bad.index[-3],t]
    assert got.close.loc[day,m.index] == bad.loc[day,('Close',m.index)]
    assert pd.isna(got.high.loc[day,m.index]) and pd.isna(got.low.loc[day,m.index])


def test_all_valid_fields_and_point_in_time_prefix_exact(raw_fixture):
    m, cols, p, raw, load = raw_fixture
    clean = load(raw)
    for k in ('close', 'high', 'low', 'volume'):
        assert_frame_equal(getattr(clean,k), getattr(p,k), check_exact=True)
    orig, ss, ls = _scores(p, cols)
    cf, cs, cl = _scores(clean, cols)
    for k in orig:
        assert_frame_equal(cf[k], orig[k], check_exact=True)
    assert_frame_equal(cs, ss, check_exact=True)
    assert_frame_equal(cl, ls, check_exact=True)
    t = cols[0]
    bad = raw.copy()
    bad.loc[bad.index[-8], ('Close', t)] *= 100
    full = load(bad)
    prefix = load(bad.iloc[:-4])
    for k in ('close','high','low','volume'):
        assert_frame_equal(getattr(full,k).loc[prefix.close.index],getattr(prefix,k),check_exact=True)
    ff, fs, fl = _scores(full, cols)
    pf, ps, pl = _scores(prefix, cols)
    for k in ff:
        assert_frame_equal(ff[k].loc[pf[k].index],pf[k],check_exact=True)
    assert_frame_equal(fs.loc[ps.index],ps,check_exact=True)
    assert_frame_equal(fl.loc[pl.index],pl,check_exact=True)


@pytest.mark.parametrize('volume',[0.,np.nan])
def test_hk_half_day_price_only_preserved_and_stays_unobserved(monkeypatch,volume):
    p = half_day_panel(HK,'2026-12-24')
    cols = list(HK.names())
    day = pd.Timestamp('2026-12-24')
    p.volume.loc[day,cols] = volume
    raw = as_download(p)
    monkeypatch.setattr(data,'_download',lambda *a, **kw:raw.copy())
    got,_ = data.load(HK)
    for name in ('close','high','low'):
        pd.testing.assert_series_equal(getattr(got,name).loc[day,cols],getattr(p,name).loc[day,cols],check_exact=True)
    assert not got.valid_bars().loc[day,cols].any()
    assert got.valid_bars().loc['2026-12-28',cols].all()
    assert got.volume.loc[day,cols].eq(0).all()


@pytest.mark.parametrize('fault',['out_of_range','negative_volume','infinite_volume'])
def test_malformed_half_day_cannot_satisfy_continuity_exception(monkeypatch,fault):
    p = half_day_panel(HK,'2026-12-24')
    cols = list(HK.names())
    day = pd.Timestamp('2026-12-24')
    if fault == 'out_of_range':
        p.close.loc[day,cols] *= 2
    elif fault == 'negative_volume':
        p.volume.loc[day,cols] = -1
    else:
        p.volume.loc[day,cols] = np.inf
    monkeypatch.setattr(data,'_download',lambda *a,**kw:as_download(p))
    with pytest.raises(RuntimeError,match=r'interior equity session 2026-12-24: genuine stock bars 0/64'):
        data.load(HK)


def test_price_only_rows_with_zero_or_missing_volume_keep_existing_stale_display(raw_fixture, capsys):
    m, cols, p, raw, load = raw_fixture
    t = cols[0]
    no_trade = raw.copy()
    days = raw.index[-12:-2]
    no_trade.loc[days, ('Volume',t)] = 0.
    no_trade.loc[days[0], ('Volume',t)] = np.nan
    got = load(no_trade)
    assert 'malformed/partial equity bars' not in capsys.readouterr().out
    for name in ('close','high','low'):
        pd.testing.assert_series_equal(getattr(got,name).loc[days,t],getattr(p,name).loc[days,t],check_exact=True)
    assert got.volume.loc[days,t].eq(0).all()
    assert not got.valid_bars().loc[days,t].any()
    assert got.valid_bars().loc[raw.index[-2],t]


def test_current_malformed_row_is_stale_and_excluded_in_actual_pipeline(raw_fixture, monkeypatch, tmp_path):
    from datetime import datetime, time
    from zoneinfo import ZoneInfo
    from hkstock import pipeline, tracking
    m, cols, p, raw, load = raw_fixture
    t = cols[0]
    bad = raw.copy()
    day = raw.index[-1]
    bad.loc[day, ('Close',t)] *= 100
    expected = load(bad)
    now = datetime.combine(day.date(), time(17), ZoneInfo(m.tz))
    monkeypatch.setattr(data,'now_hkt',lambda:now.astimezone(data.HKT))
    monkeypatch.setattr(data,'DOCS',tmp_path)
    monkeypatch.setattr(tracking,'DATA',tmp_path)
    monkeypatch.setattr(pipeline,'_fundamentals',lambda ts:{})
    monkeypatch.setattr(pipeline.events,'calendar',lambda *a,**kw:{})
    monkeypatch.setattr(pipeline.flows,'insider_buys',lambda *a,**kw:[])
    out = pipeline.run(m,use_news=False,use_ai=False,save=False)
    row = out['stocks'][t]
    assert row['stale'] and not row['suspended']
    assert row['short_score'] is None and row['long_score'] is None
    assert row['close'] == pytest.approx(expected.close.at[day,t],abs=.01)  # stale fallback
    assert t not in out['market']['evaluation_universe']
    assert not any(z['ticker']==t for z in out['short']+out['long']+out['tech'])
    assert list(tmp_path.iterdir()) == []
