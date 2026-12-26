"""Regression for bounded adjusted equity download retries (no provider calls)."""
import contextlib
import io
import sys
import types
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from hkstock import data as m

idx=pd.bdate_range("2025-01-01",periods=81)
eq=["%04d.HK"%i for i in range(1,81)]
missing=eq[-1]
bm="^HSI"
def frame(tickers,index=idx):
    cols=pd.MultiIndex.from_product([["Open","Close","High","Low","Volume"],tickers],names=["Price","Ticker"])
    a=pd.DataFrame(index=index,columns=cols,dtype=float)
    for i,t in enumerate(tickers):
        c=100.+np.arange(len(index))*.1+i/10
        for f,v in [("Open",c-.1),("Close",c),("High",c+.5),("Low",c-.5),("Volume",1000.)]:
            a[(f,t)]=v
    return a
class M:
    index=bm;key="hk";extras=[];flow_etfs=[];benchmarks=[bm];context=["^VIX"]
    def names(self):return dict.fromkeys(eq)
class Tests(unittest.TestCase):
    def setUp(self):
        self.calls=[];self.bulk=frame(eq[:-1]+[bm]);self.add=frame([missing])
        self.log=io.StringIO();self.redirect=contextlib.redirect_stdout(self.log);self.redirect.__enter__();self.addCleanup(self.redirect.__exit__,None,None,None)
        def mock(tickers,**kw):
            self.calls.append((list(tickers),dict(kw)))
            if tickers==["^VIX"]:return frame(tickers)
            if len(tickers)>1:return self.bulk.copy()
            if isinstance(self.add,Exception):raise self.add
            return self.add.copy()
        yf=types.ModuleType("yfinance")
        yf.set_tz_cache_location=lambda _:None
        yf.download=mock
        for replacement in (
            patch.dict(sys.modules, {"yfinance":yf}),
            patch.object(m.tempfile, "mkdtemp", return_value="mock-cache-no-write"),
            patch.object(m.time, "sleep", return_value=None),
        ):
            replacement.start()
            self.addCleanup(replacement.stop)
    def retry(self):
        return m._retry_missing_equities(self.bulk,eq,bm,"5y")
    def assertno(self):
        self.assertEqual(len(self.calls),0)
    def assertrej(self):
        actual=self.retry()
        pd.testing.assert_frame_equal(actual,self.bulk)
        self.assertEqual(len(self.calls),1)
        self.assertIn("did not recover",self.log.getvalue())
    def test_load_recovered(self):
        prices,g=m.load(M())
        self.assertEqual(len(self.calls),3)
        self.assertEqual(self.calls[1][0],[missing])
        self.assertFalse(self.calls[1][1]["threads"])
        self.assertTrue(self.calls[1][1]["auto_adjust"])
        self.assertEqual(self.calls[1][1]["period"],"5y")
        self.assertTrue(self.calls[0][1]["threads"])
        self.assertEqual(len(prices.close.columns),81)
        self.assertTrue(prices.valid_bars()[missing].all())
        pd.testing.assert_series_equal(prices.close[missing],self.add[("Close",missing)].rename(missing),check_names=True,check_freq=False)
        self.assertEqual(list(g.columns),["^VIX"])
    def test_absent_recovered_preserve(self):
        out=self.retry();self.assertEqual(len(self.calls),1)
        pd.testing.assert_frame_equal(out[self.bulk.columns],self.bulk)
        pd.testing.assert_index_equal(out.index,self.bulk.index)
        self.assertTrue((out[("Close",missing)]==self.add[("Close",missing)]).all())
    def test_allnull_recovered(self):
        self.bulk=pd.concat([self.bulk,self.add*np.nan],axis=1)
        self.assertTrue(self.retry()[("Close",missing)].notna().all())
        self.assertEqual(len(self.calls),1)
    def test_partial_existing_never_overwrite(self):
        partial=self.add*np.nan;partial[("Volume",missing)]=0
        self.bulk=pd.concat([self.bulk,partial],axis=1);pd.testing.assert_frame_equal(self.retry(),self.bulk);self.assertno()
    def test_latest_only_not_retry(self):
        add=self.add.copy();add.iloc[-1]=np.nan;self.bulk=pd.concat([self.bulk,add],axis=1)
        pd.testing.assert_frame_equal(self.retry(),self.bulk);self.assertno()
    def test_short_history_not_retry(self):
        add=self.add.copy();add.iloc[:30]=np.nan;self.bulk=pd.concat([self.bulk,add],axis=1)
        pd.testing.assert_frame_equal(self.retry(),self.bulk);self.assertno()
    def test_wrong_identity(self):
        self.add=frame(["OTHER"]);self.assertrej()
    def test_columns_flat(self):
        self.add.columns=self.add.columns.get_level_values(0);self.assertrej()
    def test_extra_date(self):
        self.add=frame([missing],idx.append(pd.DatetimeIndex([idx[-1]+pd.Timedelta(days=1)])));self.assertrej()
    def test_duplicate_date(self):
        self.add=frame([missing],idx.append(pd.DatetimeIndex([idx[-1]])));self.assertrej()
    def test_bad_price(self):
        self.add.iloc[-1,self.add.columns.get_loc(("High",missing))]=1;self.assertrej()
    def test_partial_row(self):
        self.add.iloc[0,self.add.columns.get_loc(("Close",missing))]=np.nan;self.assertrej()
    def test_zero_latest_volume(self):
        self.add.iloc[-1,self.add.columns.get_loc(("Volume",missing))]=0;self.assertrej()
    def test_no_latest_date(self):
        self.add=self.add.iloc[:-1];self.assertrej()
    def test_short_retry(self):
        self.add=self.add.iloc[-60:];self.assertrej()
    def test_exception_once(self):
        self.add=ValueError("database is locked");self.assertrej()
    def test_empty_once(self):
        self.add=self.add.iloc[:0];self.assertrej()
    def test_cap(self):
        self.bulk=frame(eq[:-4]+[bm]);pd.testing.assert_frame_equal(self.retry(),self.bulk);self.assertno()
    def test_coverage_64(self):
        self.bulk=frame(eq[:64]+[bm]);pd.testing.assert_frame_equal(self.retry(),self.bulk);self.assertno()
    def test_coverage_63(self):
        self.bulk=frame(eq[:63]+[bm])
        pd.testing.assert_frame_equal(self.retry(),self.bulk);self.assertno()
        self.assertIn("63/80 below 64",self.log.getvalue())
    def test_broad_outage_load(self):
        self.bulk=frame(eq[:16]+[bm])
        prices,g=m.load(M())
        self.assertEqual(list(prices.close.columns),eq[:16]+[bm])
        self.assertTrue(prices.valid_bars().all().all())
        self.assertEqual(len(self.calls),2)  # bulk and context only, no serial retry
        self.assertEqual(self.calls[-1][0],["^VIX"])
        self.assertIn("16/80 below 64",self.log.getvalue())
    def test_all_present(self):
        self.bulk=frame(eq+[bm]);pd.testing.assert_frame_equal(self.retry(),self.bulk);self.assertno()
    def test_missing_benchmark(self):
        self.bulk=frame(eq[:-1]);pd.testing.assert_frame_equal(self.retry(),self.bulk);self.assertno()
    def test_window_behavior(self):
        self.add=self.add.iloc[:0]
        with self.assertRaises(RuntimeError):m._download([missing],"5y",start="2025-01-01",end="2025-01-02")
        self.assertEqual(len(self.calls),1);self.assertTrue(self.calls[0][1]["threads"])
    def test_normal_three_attempts(self):
        self.add=self.add.iloc[:0]
        with self.assertRaises(RuntimeError):m._download([missing],"5y")
        self.assertEqual(len(self.calls),3);self.assertTrue(all(x[1]["threads"] for x in self.calls))
