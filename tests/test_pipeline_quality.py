"""Offline real-pipeline regression: stale stocks retain reference quotes but cannot be picks."""
from datetime import datetime, time
from zoneinfo import ZoneInfo
import pandas as pd
from hkstock import data, pipeline, tracking
from hkstock.universe import US
from tests.test_core import synthetic_prices


def test_live_pipeline_excludes_nontrading_stock_even_if_its_score_is_high(tmp_path, monkeypatch):
    tickers = list(US.names())[:25]
    stale = tickers[0]
    p = synthetic_prices(tickers=tuple(tickers + [US.index]))
    p.close.loc[p.close.index[-1], stale] = float("nan")
    p.observed = p.observed_bars()
    p.close = p.close.ffill(limit=5)
    p.volume.loc[p.volume.index[-1], stale] = 0
    monkeypatch.setattr(data, "load", lambda m: (p, pd.DataFrame()))
    now = datetime.combine(p.close.index[-1].date(), time(12), ZoneInfo("America/New_York"))
    monkeypatch.setattr(data, "now_hkt", lambda: now.astimezone(data.HKT))
    monkeypatch.setattr(data, "DOCS", tmp_path)
    monkeypatch.setattr(tracking, "DATA", tmp_path)
    monkeypatch.setattr(pipeline, "_fundamentals", lambda tickers: {})
    monkeypatch.setattr(pipeline.events, "calendar", lambda *a, **kw: {})
    monkeypatch.setattr(pipeline.flows, "insider_buys", lambda *a, **kw: [])
    short = pipeline.scoring.short_score
    long = pipeline.scoring.long_score
    def force_high(fn):
        def calc(*args):
            frame = fn(*args)
            frame.loc[frame.index[-1], stale] = 999
            return frame
        return calc
    monkeypatch.setattr(pipeline.scoring, "short_score", force_high(short))
    monkeypatch.setattr(pipeline.scoring, "long_score", force_high(long))
    out = pipeline.run(US, use_news=False, use_ai=False, save=False)
    picked = out["short"] + out["long"] + out["tech"] + [p for g in out["sector_best"] for p in g["picks"]]
    assert picked and all(p["ticker"] != stale for p in picked)
    assert out["session"] == "盤中"
    assert out["market"]["evaluation_asof"] == p.close.index[-2].date().isoformat()
    assert out["stocks"][stale]["stale"] is True
    assert out["stocks"][stale]["short_score"] is None and out["stocks"][stale]["long_score"] is None
    assert out["stocks"][stale]["close"] > 0
