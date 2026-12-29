"""Point-in-time equity score history admission; all data are offline fixtures."""
from dataclasses import replace
from datetime import datetime, time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal

from hkstock import data, indicators, pipeline, scoring, tracking
from hkstock.universe import US, HK
from tests.test_core import synthetic_prices
from tests.test_benchmark_continuity import half_day_panel, as_download

FIELDS = ('close', 'high', 'low', 'volume')


def _raw(p):
    return pd.concat({k.title(): getattr(p, k) for k in FIELDS}, axis=1)


def _scores(p, cols, mask):
    f = indicators.features(p)
    return scoring.short_score(f, cols, mask), scoring.long_score(f, cols, mask)


def test_history_exact_boundary_and_resumption():
    p = synthetic_prices(n_days=80)
    ticker = 'AAA'
    # 60 observed bars are insufficient; 61 count, no reset on suspension.
    p.volume.loc[p.close.index[61:64], ticker] = 0
    got = p.signal_eligible()[ticker]
    assert not got.iloc[:60].any()
    assert bool(got.iloc[60])
    assert not got.iloc[61:64].any()
    assert got.iloc[64:].all()
    assert p.valid_bars()[ticker].iloc[:61].all()
    assert p.close[ticker].iloc[:61].notna().all()


def test_invalid_incomplete_and_zero_volume_rows_do_not_accumulate():
    p = synthetic_prices(n_days=71)
    ix, t = p.close.index, 'AAA'
    p.high.at[ix[2], t] = np.nan
    p.volume.at[ix[3], t] = 0
    p.close.at[ix[4], t] = -1
    p.low.at[ix[5], t] = np.inf
    p.high.at[ix[6], t] = p.low.at[ix[6], t] / 2
    p.close.at[ix[7], t] = p.high.at[ix[7], t] * 2
    p.close.at[ix[8], t] = p.low.at[ix[8], t] / 2
    # The combined malformed-bar gate rejects close outside the high/low range.
    assert not p.valid_bars().loc[ix[7:9], t].any()
    got = p.signal_eligible()[t]
    assert not got.iloc[:67].any()
    assert got.iloc[67:].all()
    # Invalid current close after maturity cannot enter percentile ranks.
    p.close.at[ix[-1], t] = p.high.at[ix[-1], t] * 2
    assert not p.signal_eligible().at[ix[-1], t]


def test_hk_half_day_continuity_only_does_not_count_for_admission(monkeypatch):
    p = half_day_panel(HK, '2026-12-24')
    # Keep the existing full real panel for the interior quality check, but make
    # one stock reach exactly its sixtieth real observation before the half-day.
    t = next(iter(HK.names()))
    d = pd.Timestamp('2026-12-24')
    ix = p.close.index
    at = ix.get_loc(d)
    for k in FIELDS:
        getattr(p, k).loc[ix[:at-60], t] = np.nan
    monkeypatch.setattr(data, '_download', lambda *a, **kw: as_download(p))
    got, _ = data.load(HK)
    assert got.close[t].at[d] > 0
    assert not got.valid_bars()[t].at[d]
    assert not got.signal_eligible()[t].at[d]
    assert not got.signal_eligible()[t].iloc[:at+1].any()
    # The first genuine next session, not the continuity-only half-day, is #61.
    next_day = got.close.index[got.close.index.get_loc(d)+1]
    assert got.signal_eligible().at[next_day,t]


def _cohort(monkeypatch):
    names = dict(list(US.names().items())[:25]); cols = list(names)
    m = replace(US, themes={'test':names}, benchmarks={US.index:US.index_name,US.tech:US.tech_name},
                context={}, extras={}, flow_etfs={}, tech_themes=('test',))
    p = synthetic_prices(n_days=321, tickers=tuple(cols+[m.index,m.tech]), seed=27)
    t = cols[-1]
    for k in FIELDS:
        getattr(p,k).loc[p.close.index[:-61],t] = np.nan
    raw = _raw(p)
    def load(frame):
        monkeypatch.setattr(data,'_download',lambda ts,*a,**kw:frame.copy() if ts else pd.DataFrame())
        return data.load(m)[0]
    return m, cols, t, raw, load


def test_actual_raw_split_future_61st_bar_changes_old_but_not_new_ranks(monkeypatch):
    m, cols, t, raw, load = _cohort(monkeypatch)
    p, pre = load(raw), load(raw.iloc[:-1])
    common = cols[:-1]
    assert t in p.close and t not in pre.close  # original full-window gate preserved
    assert p.valid_bars()[t].sum() == 61
    assert not p.signal_eligible()[t].iloc[:-1].any()
    assert p.signal_eligible()[t].iloc[-1]
    # Existing PR23 observed-only masks produce different earlier valid scores
    # when an extra future bar causes _split to admit the young stock.
    old, _ = _scores(p,cols,p.valid_bars()[cols])
    oldpre, _ = _scores(pre,common,pre.valid_bars()[common])
    unequal = (old.loc[oldpre.index,common]-oldpre).abs().gt(1e-10)
    assert unequal.any().any()
    full = _scores(p,cols,p.signal_eligible()[cols])
    prefix = _scores(pre,common,pre.signal_eligible()[common])
    for frame, prior in zip(full,prefix):
        assert_frame_equal(frame.loc[prior.index,common],prior,check_exact=True)
        assert frame[t].iloc[:-1].isna().all()
    assert pd.notna(full[0][t].iloc[-1])


def test_mature_all_valid_current_rank_exact_parity_and_feature_history():
    p=synthetic_prices(n_days=320)
    cols=['AAA','BBB','CCC']; f=indicators.features(p)
    orig={k:v.copy(deep=True) for k,v in f.items()}
    old=_scores(p,cols,p.valid_bars()[cols]); new=_scores(p,cols,p.signal_eligible()[cols])
    for a,b in zip(old,new):
        assert_frame_equal(a.iloc[60:],b.iloc[60:],check_exact=True)
    assert not new[0].iloc[:60].notna().any().any()
    for k in f: assert_frame_equal(f[k],orig[k],check_exact=True)


def test_actual_pipeline_admission_not_quality_or_display_and_no_write(monkeypatch,tmp_path):
    m,cols,t,raw,load=_cohort(monkeypatch)
    # Keep >60 nonmissing Close observations but have exactly 60 genuine bars.
    raw.loc[raw.index[-10],('Volume',t)]=0.
    p=load(raw)
    assert t in p.close
    assert p.valid_bars()[t].sum()==60
    assert p.tradable()[t] and not p.signal_eligible()[t].iloc[-1]
    now=datetime.combine(p.close.index[-1].date(),time(17),ZoneInfo(m.tz))
    monkeypatch.setattr(data,'now_hkt',lambda:now.astimezone(data.HKT))
    monkeypatch.setattr(data,'DOCS',tmp_path)
    monkeypatch.setattr(tracking,'DATA',tmp_path)
    monkeypatch.setattr(pipeline,'_fundamentals',lambda *a,**kw:{})
    monkeypatch.setattr(pipeline.events,'calendar',lambda *a,**kw:{})
    monkeypatch.setattr(pipeline.flows,'insider_buys',lambda *a,**kw:[])
    capture={}; run=pipeline.backtest.run; plan=pipeline.levels.test_short_plan
    def inspect_bt(prices,short,long,*a,**kw):
        capture['short'],capture['long']=short,long
        return run(prices,short,long,*a,**kw)
    def inspect_plan(prices,short,*a,**kw):
        capture['plan']=short
        return plan(prices,short,*a,**kw)
    monkeypatch.setattr(pipeline.backtest,'run',inspect_bt)
    monkeypatch.setattr(pipeline.levels,'test_short_plan',inspect_plan)
    out=pipeline.run(m,use_news=False,use_ai=False,save=False)
    expected=_scores(p,cols,p.signal_eligible()[cols])
    for k,f in zip(('short','long','plan'),(*expected,expected[0])):
        assert_frame_equal(capture[k],f,check_exact=True)
    assert out['stocks'][t]['close']>0 and not out['stocks'][t]['stale']
    assert out['stocks'][t]['short_score'] is None and out['stocks'][t]['long_score'] is None
    assert t not in out['market']['evaluation_universe']
    assert not any(x['ticker']==t for x in out['short']+out['long']+out['tech'])
    assert list(tmp_path.iterdir())==[]


def test_combined_loader_malformed_bar_does_not_create_the_61st_observation(monkeypatch):
    m, cols, t, raw, load = _cohort(monkeypatch)
    # 62 apparent close rows, but one malformed in-range failure, so only
    # the final date is the actual 61st observation. A prefix still admits
    # the column at the loader boundary, because it has 61 raw closes.
    for k in FIELDS:
        raw.loc[raw.index[-62], (k.title(), t)] = raw.loc[raw.index[-61], (k.title(), t)]
    fault = raw.index[-11]
    prev = raw.index[-12]
    raw.loc[fault, ('Close', t)] *= 10
    p, pre = load(raw), load(raw.iloc[:-1])
    assert t in pre.close and t in p.close
    assert not p.valid_bars().at[fault, t]
    assert p.close.at[fault, t] == p.close.at[prev, t]
    assert pre.valid_bars()[t].sum() == 60
    assert p.valid_bars()[t].sum() == 61
    assert not pre.signal_eligible()[t].any()
    assert not p.signal_eligible()[t].iloc[:-1].any()
    assert p.signal_eligible()[t].iloc[-1]
    full_scores = _scores(p, cols, p.signal_eligible()[cols])
    prior_scores = _scores(pre, cols, pre.signal_eligible()[cols])
    for full, prior in zip(full_scores, prior_scores):
        assert_frame_equal(full.loc[prior.index], prior, check_exact=True)
        assert full[t].iloc[:-1].isna().all()
    assert pd.notna(full_scores[0][t].iloc[-1])
    # Admission does not bypass the independent 200/250-session long-score features.
    assert pd.isna(full_scores[1][t].iloc[-1])
