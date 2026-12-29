"""Daily cross-sectional rank eligibility: no network or live data writes."""
from datetime import datetime, time
from zoneinfo import ZoneInfo
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from hkstock import data, indicators, pipeline, scoring, tracking
from hkstock.universe import US
from tests.test_core import synthetic_prices


@pytest.mark.parametrize('values', [
    [1, 2, 3, 4, 100],
    [4, 4, 1, np.nan, -100],
])
def test_rank_on_same_day_traded_available_factor_values(values):
    cols, index = list('ABCDS'), pd.bdate_range('2025-02-03', periods=2)
    x = pd.DataFrame([values, values], columns=cols, index=index)
    obs = pd.DataFrame(True, columns=cols, index=index)
    obs.loc[index[0], 'S'] = False
    obs.loc[index[1], 'B'] = False
    # Deliberately reorder both axes; masks must align by date / ticker, not position.
    got = scoring._rank(x, obs.iloc[::-1, ::-1])
    for day in index:
        members = obs.columns[obs.loc[day]]
        expected = x.loc[day, members].rank(pct=True)
        pd.testing.assert_series_equal(got.loc[day, members], expected)
        assert got.loc[day, obs.columns[~obs.loc[day]]].isna().all()
    assert x.iloc[0, -1] == values[-1]


def test_untraded_rank_column_cannot_reverse_valid_stock_ranking():
    # Four valid names out of five (80% coverage). One excluded member between
    # A/B momentum changes their ordering if it enters the rank denominator.
    cols = list('ABCDS')
    idx = pd.DatetimeIndex(['2025-02-04'])
    frame = lambda row: pd.DataFrame([row], index=idx, columns=cols)
    f = {'mom_12_1': frame([3, 2, 1, 4, 2.5]), 'vol60': frame([3, 2, 4, 1, .5]),
         'drawdown': frame([-.3, -.2, -.4, -.1, -.05]), 'above_ma200': frame([0]*5),
         'ma200': frame([100]*5)}
    observed = frame([True, True, True, True, False])
    old = scoring.long_score(f, cols).iloc[0].drop('S')
    new = scoring.long_score(f, cols, observed).iloc[0]
    assert old['A'] == pytest.approx(46) and old['B'] == pytest.approx(41)
    assert new['A'] == pytest.approx(48.75) and new['B'] == pytest.approx(51.25)
    assert old['A'] > old['B'] and new['B'] > new['A']
    assert pd.isna(new['S'])


def _score_pair(f, cols, observed=None):
    return (scoring.short_score(f, cols, observed), scoring.long_score(f, cols, observed))


def _assert_daily_reference(f, cols, obs, got):
    # Literal per-date eligible-column calculation using the unchanged registered
    # reference score as independent oracle. All other features remain unmodified.
    for day in obs.index:
        active = [c for c in cols if obs.at[day, c]]
        dated = {k: v.loc[[day], active] for k, v in f.items()}
        expected = _score_pair(dated, active)
        for actual, oracle in zip(got, expected):
            assert_frame_equal(actual.loc[[day], active], oracle)
            assert actual.loc[day, [c for c in cols if c not in active]].isna().all()


def test_all_valid_identical_and_original_feature_history_unchanged():
    p = synthetic_prices(n_days=290)
    cols = ['AAA', 'BBB', 'CCC']
    f = indicators.features(p)
    original = {k: v.copy(deep=True) for k, v in f.items()}
    before = _score_pair(f, cols)
    after = _score_pair(f, cols, p.valid_bars()[cols])
    for old, new in zip(before, after):
        assert_frame_equal(old, new, check_exact=True)
    for k in f:
        assert_frame_equal(original[k], f[k], check_exact=True)


def test_date_specific_mask_preserves_missing_factor_and_other_dates():
    p = synthetic_prices(n_days=275, tickers=('AAA','BBB','CCC','DDD','^IDX'))
    cols = ['AAA', 'BBB', 'CCC', 'DDD']
    f = indicators.features(p)
    obs = p.valid_bars()[cols].copy()
    day = obs.index[-4]
    # A factor is missing despite a genuine bar. It does not enter that factor's
    # percentile; the same stock remains in other available factor rankings.
    f['ret20'].at[day, 'AAA'] = np.nan
    f['drawdown'].at[day, 'AAA'] = np.nan
    obs.loc[day, 'BBB'] = False
    obs.loc[obs.index[-2], 'CCC'] = False
    originals = {k: v.copy(deep=True) for k, v in f.items()}
    got = _score_pair(f, cols, obs)
    _assert_daily_reference({k: v.iloc[-5:] for k,v in f.items()}, cols, obs.iloc[-5:], got)
    assert np.isnan(got[0].at[day, 'AAA']) and np.isnan(got[1].at[day, 'AAA'])
    assert obs.at[day, 'AAA'] and pd.isna(got[0].at[day, 'BBB'])
    assert pd.notna(got[0].at[obs.index[-1], 'CCC'])  # resumption
    # Even after becoming suspended later, prior genuine bars still contribute.
    baseline = _score_pair(f, cols)
    for old, new in zip(baseline, got):
        assert_frame_equal(old.iloc[:-5], new.iloc[:-5], check_exact=True)
    for k in f:
        assert_frame_equal(originals[k], f[k], check_exact=True)


@pytest.fixture
def observed_raw(monkeypatch):
    names = dict(list(US.names().items())[:25]); cols = list(names)
    m = replace(US, themes={'test': names}, benchmarks={US.index: US.index_name,US.tech:US.tech_name},
                context={}, extras={}, flow_etfs={}, tech_themes=('test',))
    bars = synthetic_prices(n_days=321, tickers=tuple(cols + [m.index, m.tech]), seed=99)
    # Missing one interior session, one final-day partial, and a stock that has
    # finite OHLC but no volume for the last 10 days.
    d = bars.close.index[-12]
    bars.close.at[d, cols[0]] = np.nan
    bars.high.at[d, cols[0]] = np.nan
    bars.low.at[d, cols[0]] = np.nan
    bars.volume.at[d, cols[0]] = np.nan
    bars.high.iloc[-1, bars.high.columns.get_loc(cols[1])] = np.nan
    bars.volume.loc[bars.volume.index[-10:], cols[2]] = 0.
    raw = pd.concat({name.title(): getattr(bars,name) for name in ('close','high','low','volume')},axis=1)
    def load_panel(frame):
        monkeypatch.setattr(data, '_download', lambda tickers, *a, **kw: frame.copy() if tickers else pd.DataFrame())
        return data.load(m)[0]
    return m, cols, d, raw, load_panel


def test_raw_prefix_invariance_for_existing_cohort_and_resume(observed_raw):
    m, cols, d, raw, load_panel = observed_raw
    full = load_panel(raw)
    prefix = load_panel(raw.iloc[:-5])
    f = indicators.features(full); f0 = indicators.features(prefix)
    assert pd.notna(full.close.at[d, cols[0]])  # display ffill exists
    assert not full.valid_bars().at[d, cols[0]]
    assert full.valid_bars().at[full.close.index[-1], cols[0]]
    assert pd.notna(full.high.at[full.close.index[-1], cols[1]])  # display ffill
    assert not full.valid_bars().iat[-1, 1]
    s = _score_pair(f, cols, full.valid_bars()[cols])
    s0 = _score_pair(f0, cols, prefix.valid_bars()[cols])
    for extended, prior in zip(s, s0):
        assert_frame_equal(extended.loc[prior.index], prior, check_exact=True)
        assert pd.isna(extended.at[d, cols[0]]) and pd.notna(extended.iloc[-1][cols[0]])
        assert pd.isna(extended.iloc[-1][cols[1]]) and pd.isna(extended.iloc[-1][cols[2]])


def test_real_loader_and_pipeline_use_masked_scores_in_live_and_backtest(observed_raw, tmp_path, monkeypatch):
    m, cols, d, raw, load_panel = observed_raw
    p = load_panel(raw)
    now = datetime.combine(p.close.index[-1].date(), time(17), ZoneInfo(m.tz))
    monkeypatch.setattr(data, 'now_hkt', lambda: now.astimezone(data.HKT))
    monkeypatch.setattr(data, 'DOCS', tmp_path)
    monkeypatch.setattr(tracking, 'DATA', tmp_path)
    monkeypatch.setattr(pipeline, '_fundamentals', lambda tickers: {})
    monkeypatch.setattr(pipeline.events, 'calendar', lambda *a, **kw: {})
    monkeypatch.setattr(pipeline.flows, 'insider_buys', lambda *a, **kw: [])
    captured = {}; run = pipeline.backtest.run; plan = pipeline.levels.test_short_plan
    def inspect_backtest(prices, short, long, *a, **kw):
        captured['short'], captured['long'] = short, long
        return run(prices, short, long, *a, **kw)
    def inspect_plan(prices, short, *a, **kw):
        captured['plan'] = short
        return plan(prices, short, *a, **kw)
    monkeypatch.setattr(pipeline.backtest, 'run', inspect_backtest)
    monkeypatch.setattr(pipeline.levels, 'test_short_plan', inspect_plan)
    out = pipeline.run(m, use_news=False, use_ai=False, save=False)
    f = indicators.features(p); obs = p.valid_bars()[cols]
    obs = obs & obs.cumsum().gt(60)  # all raw prices in this fixture have valid ranges
    expected = _score_pair(f, cols, obs)
    for key, frame in zip(('short','long','plan'), (*expected, expected[0])):
        assert_frame_equal(captured[key], frame, check_exact=True)
    _assert_daily_reference({k:v.loc[[d,obs.index[-1]]] for k,v in f.items()}, cols,
                            obs.loc[[d,obs.index[-1]]], expected)
    last = obs.index[-1]
    excluded = set(cols[1:3]); assert set(obs.columns[~obs.loc[last]]) == excluded
    assert set(out['market']['evaluation_universe']) == set(cols) - excluded
    assert out['session'] == '收市後'
    for t in cols:
        row=out['stocks'][t]
        for key, mat in zip(('short_score','long_score'), expected):
            expected_score = mat.at[last,t]
            if pd.isna(expected_score): assert row[key] is None
            else: assert row[key] == pytest.approx(expected_score, abs=0.000051)
    assert out['stocks'][cols[1]]['stale'] and out['stocks'][cols[2]]['suspended']
    assert out['stocks'][cols[1]]['close'] > 0 and out['stocks'][cols[2]]['close'] > 0
    assert not any(t['ticker'] in excluded for t in out['short']+out['long']+out['tech'])
    # No live log or market publication from the offline run.
    assert list(tmp_path.iterdir()) == []
