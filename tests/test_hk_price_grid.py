"""Research candidate: explicit HKEX grid and prospective-only plan cohort.

The independent integer-mill oracle has its own bands (no implementation imports).
No actual positions, raw provider data downloads or frozen-ledger writes.
"""
from copy import deepcopy
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

from hkstock import data, indicators, levels, paper, pipeline, plans, tracking
from hkstock.universe import HK, US
from tests.test_core import synthetic_prices


D0 = date(2027, 1, 4)
NOW = datetime(2027, 1, 4, 9, tzinfo=timezone.utc)
PHASE_DAYS = [date(2025, 8, 1), date(2025, 8, 4), date(2026, 8, 2), date(2026, 8, 3), D0]
KNOWN = "0700.HK"


def oracle_bands(d):
    phase1 = d >= date(2025, 8, 4)
    phase2 = d >= date(2026, 8, 3)
    return [(250, 1), (500, 5), (10_000, 5 if phase2 else 10),
            (20_000, 10 if phase1 else 20), (50_000, 20 if phase1 else 50),
            (100_000, 50), (200_000, 100), (500_000, 200), (1_000_000, 500),
            (2_000_000, 1000), (5_000_000, 2000), (9_995_000, 5000)]


def oracle_neighbours(x, d):
    # enumerate local surrounding valid grid entries at every band endpoint;
    # integer mills / rational comparison is independent of decimal rounding.
    lo, hi = [], []
    lower = 9
    for top, step in oracle_bands(d):
        a = max((lower // step + 1) * step, 10)
        b = top
        if a <= b:
            scaled = x * 1000 / step
            n = int(scaled)
            for k in {a, b, n * step, (n + 1) * step}:
                if a <= k <= b:
                    val = Decimal(k) / 1000
                    if val <= x:
                        lo.append(val)
                    if val >= x:
                        hi.append(val)
        lower = top
    return max(lo), min(hi)


@pytest.mark.parametrize("day", PHASE_DAYS)
def test_exchange_bands_against_independent_mill_oracle(day):
    # At / either side of each inclusive boundary and at midpoints, for every
    # phase. Endpoints are important: 20 belongs to preceding band, 20.01 does not.
    values = {Decimal("0.01"), Decimal("7.945"), Decimal("7.9475"), Decimal("15.025"),
              Decimal("20.15"), Decimal("20.25"), Decimal("33.75"), Decimal("9995")}
    for top, step in oracle_bands(day):
        for delta in (-step, -step/2, -1, 0, 1, step/2, step):
            x = (Decimal(top) + Decimal(str(delta))) / 1000
            if Decimal(".01") <= x <= Decimal("9995"):
                values.add(x)
    for x in sorted(values):
        lo, hi = oracle_neighbours(x, day)
        down = Decimal(str(levels.table01_price(x, day, KNOWN, "down")))
        near = Decimal(str(levels.table01_price(x, day, KNOWN)))
        assert down == lo
        assert near in (lo, hi)
        assert abs(near - x) == min(x - lo, hi - x)
        assert levels.valid_table01(near, day, KNOWN)
        assert levels.valid_table01(down, day, KNOWN)
        assert levels.valid_table01(x, day, KNOWN) == (lo == x == hi)


@pytest.mark.parametrize("p,before,phase1,phase2", [
    ("7.945", False, False, True), ("10", True, True, True),
    ("10.005", False, False, False), ("15.03", False, True, True),
    ("20", True, True, True), ("20.01", False, False, False),
    ("20.02", False, True, True), ("20.15", True, False, False),
    ("50", True, True, True), ("50.02", False, False, False),
    ("50.05", True, True, True), ("9995", True, True, True),
])
def test_exact_phase_change(p, before, phase1, phase2):
    for d, expected in zip([PHASE_DAYS[0], PHASE_DAYS[1], PHASE_DAYS[3]], [before, phase1, phase2]):
        assert levels.valid_table01(p, d, KNOWN) == expected


@pytest.mark.parametrize("x", [None, 0, -1, .009, 9995.01, float("nan"), float("inf"), True])
def test_invalid_price_does_not_clamp(x):
    assert levels.table01_price(x, D0, KNOWN) is None
    assert not levels.valid_table01(x, D0, KNOWN)


def test_explicit_classification_and_unknown_suffix_fails_closed():
    assert set(levels.HK_GRID_TICKERS) == set(HK.names())
    assert len(levels.HK_GRID_TICKERS) == 80
    assert levels.valid_table01(7.945, D0, "0823.HK")  # explicitly reviewed REIT
    for ticker in ("3033.HK", "2800.HK", "9998.HK", "^HSI", "AAPL"):
        assert levels.table01_price(7.945, D0, ticker) is None
        assert not levels.valid_table01(7.945, D0, ticker)


def plan_frames(day=D0, ticker=KNOWN, **updates):
    values = dict(entry_low=7.946, entry_high=7.999, stop=7.891, t1=8.034, t2=8.081,
                  atr=.055, support=7.947, res20=8.034, res250=8.131,
                  zone_low=7.8, zone_high=7.9, long_stop=7.7, long_target=8.11)
    values.update(updates)
    return {name: pd.DataFrame({ticker: [value]}, index=[pd.Timestamp(day)])
            for name, value in values.items()}


def test_new_order_levels_and_diagnostics_use_rounded_references_not_raw():
    L = plan_frames()
    original = {k: v.copy(deep=True) for k, v in L.items()}
    out = levels.plan_for(L, KNOWN, "hk")
    sh = out["short"]
    assert (sh["entry_low"], sh["entry_high"], sh["stop"], sh["t1"], sh["t2"]) == (7.945, 7.995, 7.89, 8.035, 8.08)
    assert sh["grid_status"] == "verified"
    mid = (7.945 + 7.995) / 2
    assert sh["rr"] == round((8.035 - mid) / (mid - 7.89), 2)
    assert sh["stop_pct"] == round((7.89 / mid - 1) * 100, 1)
    assert sh["t1_pct"] == round((8.035 / mid - 1) * 100, 1)
    assert out["price_grid"] == {"policy": levels.HK_GRID_POLICY, "asof": "2027-01-04", "instrument": "table01"}
    for k in L:
        pd.testing.assert_frame_equal(L[k], original[k])
    assert out["support"] == 7.945 and out["resistance"] == 8.035


@pytest.mark.parametrize("updates", [
    {"entry_low": 7.949, "stop": 7.946}, # both become same price
    {"t2": 8.033},                      # targets collapse into same price
    {"t1": 7.994},                      # target below entry high
    {"stop": .005},                     # no fabricated minimum price
    {"t1": 9996},                       # no fabricated upper-bound price
])
def test_invalid_order_after_rounding_has_no_execution_references(updates):
    sh = levels.plan_for(plan_frames(**updates), KNOWN, "hk")["short"]
    assert sh["grid_status"] == "invalid"
    assert all(sh[k] is None for k in ("entry_low", "entry_high", "stop", "t1", "t2", "rr"))


def test_old_rows_us_and_excluded_plan_values_preserved():
    old = levels.plan_for(plan_frames(date(2026, 12, 31)), KNOWN, "hk")
    new_unknown = levels.plan_for(plan_frames(ticker="3033.HK"), "3033.HK", "hk")
    assert "price_grid" not in old
    for part in ("short", "long"):
        assert new_unknown[part]["grid_status"] == "unclassified"
        assert {k:v for k,v in new_unknown[part].items() if k!="grid_status"} == old[part]
    for k in ("support", "resistance", "high52"):
        assert new_unknown[k] == old[k]
    us_old = levels.plan_for(plan_frames(date(2026,12,31), ticker="NVDA"), "NVDA", "us")
    us_new = levels.plan_for(plan_frames(ticker="NVDA"), "NVDA", "us")
    assert us_old == us_new and "price_grid" not in us_new


def artifact(day=D0, ticker=KNOWN):
    return {"session": "收市後", "asof": day.isoformat(), "market": {"plan_grid_policy": levels.HK_GRID_POLICY},
            "short": [{"ticker": ticker, "score": 90, "name": "Test",
                       "plan": levels.plan_for(plan_frames(day, ticker), ticker, "hk")}],
            "tech": [], "regime": {"label": "test"}}


def test_first_write_and_separate_cohort_preserves_previous_verdict():
    outcome = {"status":"done","final":True,"entry":46.15,"exit":47.15,"why":"到目標","net":.01,
               "idx":0.02,"base":{"net":.02}}
    old = {"t":"9633.HK","name":"old","el":46.11,"eh":46.15,"stop":43.15,"t1":47.15,"out":outcome}
    frozen = {"pass":False,"taken":"2026-12-30 17:19","done":317,"signal_days":30,"day_mean":-.0067,"excess_mean":-.0082}
    log = {"hk":{"2026-11-17":{"plans":[old]}}, "verdict":{"hk":frozen}}
    baseline = deepcopy(log)
    d = artifact()
    assert plans.record(log,"hk",d,D0,NOW)
    assert log["hk"]["2026-11-17"] == baseline["hk"]["2026-11-17"]
    assert log["verdict"]["hk"] == baseline["verdict"]["hk"]
    day = log["hk"]["2027-01-04"]
    assert day["cohort"] == plans.HK_GRID_COHORT
    rec = day["plans"][0]
    assert rec["eh"] == 7.995 and rec["grid_asof"] == D0.isoformat()
    assert not rec.get("out")
    new_snapshot = deepcopy(log)
    assert not plans.record(log,"hk",artifact(ticker="3033.HK"),D0,NOW)
    assert log == new_snapshot
    view = plans.build_view(log,NOW)
    assert view["markets"]["hk"]["done"] == 1
    assert view["markets"]["hk"]["verdict"] == frozen
    assert view["markets"][plans.HK_GRID_COHORT]["plans"] == 1
    assert view["markets"][plans.HK_GRID_COHORT]["done"] == 0
    assert view["markets"][plans.HK_GRID_COHORT]["verdict"] is None
    assert log["hk"]["2026-11-17"] == baseline["hk"]["2026-11-17"]
    assert log["verdict"]["hk"] == baseline["verdict"]["hk"]


@pytest.mark.parametrize("malformed", ["unknown", "missing", "wrong-date", "off-grid", "missing-market-policy", "collapsed"])
def test_unverified_new_candidate_is_recorded_invalid_not_legacy(malformed):
    d = artifact(ticker="3033.HK" if malformed=="unknown" else KNOWN)
    p = d["short"][0]["plan"]
    if malformed == "missing":
        p.pop("price_grid")
    elif malformed == "wrong-date":
        p["price_grid"]["asof"] = "2027-01-05"
    elif malformed == "off-grid":
        p["short"]["entry_high"] = 7.994
    elif malformed == "missing-market-policy":
        d["market"].clear()
    elif malformed == "collapsed":
        p["short"]["stop"] = p["short"]["entry_low"]
    log={}
    assert plans.record(log,"hk",d,D0,NOW)
    rec = log["hk"][D0.isoformat()]["plans"][0]
    assert rec["out"] == {"status":"invalid","final":True,"reason":"price-grid-unverified-or-invalid"}
    view=plans.build_view(log,NOW)
    assert view["markets"]["hk"]["plans"] == 0
    assert view["markets"][plans.HK_GRID_COHORT]["invalid"] == 1


def test_new_forward_simulate_only_uses_frozen_grid_and_unchanged_fill_rules():
    log={}
    plans.record(log,"hk",artifact(),D0,NOW)
    rec=log["hk"][D0.isoformat()]["plans"][0]
    days=pd.bdate_range("2027-01-04",periods=14)
    def frame():
        f = pd.DataFrame({"Open":8.01,"High":8.02,"Low":8.0,"Close":8.01,
                          "Dividends":0.,"Stock Splits":0.}, index=days)
        f.loc[days[1], "Low"]=7.99 # through limit, nonopening fill
        f.loc[days[2], "High"]=8.04 # through target, target exit
        return f
    bars=paper.Bars({KNOWN:frame(),"^HSI":frame()})
    out=plans.simulate(rec,bars,"hk",D0,days[-1].date())
    assert out["status"] == "done" and out["final"] and not out["at_open"]
    assert out["entry"] == 7.995 and out["exit"] == 8.035
    assert out["why"] == "到目標"
    assert plans.simulate({**rec,"eh":7.997},bars,"hk",D0,days[-1].date())["status"] == "invalid"
    # Legacy limit simulation retains old semantics even if now off-grid.
    legacy={k:v for k,v in rec.items() if k not in ("grid_policy","grid_asof")}
    legacy["eh"]=7.997
    assert plans.simulate(legacy,bars,"hk",D0,days[-1].date())["entry"] == 7.997


def test_grid_verdict_separate_from_already_frozen_legacy():
    def day(net):
        return {"cohort":plans.HK_GRID_COHORT,"plans":[{"t":"0700.HK","name":"future","eh":7.995,"stop":7.89,"t1":8.035,
                "out":{"status":"done","final":True,"why":"到目標","net":net,"idx":0.,"base":{"net":0.}}} for _ in range(5)]}
    # Synthetic result is purely to prove schema/verdict state isolation, not real performance.
    records={d.date().isoformat():day(.02 + .001*(i%5)) for i,d in enumerate(pd.date_range(D0,periods=30))}
    frozen={"taken":"old","pass":False,"done":317}
    log={"hk":records,"verdict":{"hk":deepcopy(frozen)}}
    v=plans.build_view(log,NOW)
    assert v["markets"]["hk"]["verdict"] == frozen
    assert v["markets"][plans.HK_GRID_COHORT]["verdict"]["pass"] is True
    only = deepcopy(log["verdict"][plans.HK_GRID_COHORT])
    v=plans.build_view(log,NOW)
    assert v["markets"][plans.HK_GRID_COHORT]["verdict"] == only


def test_native_pipeline_future_entrypoint_grid_only_changes_plan_fields(monkeypatch,tmp_path):
    from dataclasses import replace
    tickers=list(HK.names())[:25]
    # Actual listed/trading HK days keep the existing continuity gate meaningful.
    days=[d for d in pd.date_range("2025-09-01",D0) if paper.is_trading("hk",d.date())]
    p=synthetic_prices(n_days=len(days),tickers=tuple(tickers+[HK.index]))
    for name in ("close","high","low","volume"):
        frame=getattr(p,name)
        frame.index=pd.DatetimeIndex(days)
    m=replace(HK,themes={"test":{t:HK.names()[t] for t in tickers}},benchmarks={HK.index:HK.index_name})
    monkeypatch.setattr(data,"load",lambda _: (p,pd.DataFrame()))
    monkeypatch.setattr(data,"now_hkt",lambda:datetime.combine(D0,time(17),ZoneInfo(m.tz)).astimezone(data.HKT))
    monkeypatch.setattr(data,"DOCS",tmp_path/"docs")
    monkeypatch.setattr(tracking,"DATA",tmp_path/"data")
    monkeypatch.setattr(pipeline,"_fundamentals",lambda *a,**kw:{})
    monkeypatch.setattr(pipeline.events,"calendar",lambda *a,**kw:{})
    monkeypatch.setattr(pipeline.flows,"southbound_history",lambda:pd.Series(dtype=float))
    monkeypatch.setattr(pipeline.flows,"southbound_top",lambda:[])
    originals={n:getattr(p,n).copy(deep=True) for n in ("close","high","low","volume")}
    first= pipeline.run(m,use_news=False,use_ai=False,save=True)
    signal = tracking._log(m.suffix).read_bytes()
    assert first["market"]["plan_grid_policy"] == levels.HK_GRID_POLICY
    # Compare the same deterministic input with candidate disabled.
    monkeypatch.setattr(levels,"HK_GRID_START",date(2099,1,1))
    before=pipeline.run(m,use_news=False,use_ai=False,save=True)
    assert "plan_grid_policy" not in before["market"]
    assert tracking._log(m.suffix).read_bytes()==signal
    for key in ("backtest","weights","regime","themes","live"):
        assert first[key] == before[key], key
    for ticker, row in first["stocks"].items():
        assert {k:v for k,v in row.items() if k!="plan"} == {k:v for k,v in before["stocks"][ticker].items() if k!="plan"}
        assert row["plan"]["price_grid"]["instrument"]=="table01"
    for k in ("short","long","tech"):
        assert [{x:y for x,y in i.items() if x!="plan"} for i in first[k]]==[{x:y for x,y in i.items() if x!="plan"} for i in before[k]]
    for n in originals: pd.testing.assert_frame_equal(getattr(p,n), originals[n])


@pytest.mark.skipif(shutil.which("node") is None,reason="Node.js required for dashboard check")
def test_browser_plan_render_shows_half_cent_and_segregated_sample():
    html=(Path(__file__).resolve().parents[1]/"docs"/"index.html").read_text(encoding="utf-8")
    helpers=html.split("const px =",1)[1].split("const fxOf",1)[0]
    helpers="const px ="+helpers
    block="function planBlock"+html.split("function planBlock",1)[1].split("function pickCard",1)[0]
    render="const PLAN_STATUS"+html.split("const PLAN_STATUS",1)[1].split("function checkNote",1)[0]
    js = """const num=(v,d)=>Number(v).toFixed(d), cls=()=>"", esc=x=>String(x), pct=(v,d)=>(v*100).toFixed(d)+"%", ap=pct;
const sizeLine=()=>"SIZE", els={}, $=k=>els[k]??=( {} );
"""+helpers+block+render+"""
const grid={policy:"hkex-table01-v1",instrument:"table01"}, raw={entry_low:7.945,entry_high:7.995,stop:7.89,t1:8.035,t2:8.08,rr:2,stop_pct:-1,t1_pct:1,grid_status:"verified"};
const out=planBlock({plan:{price_grid:grid,short:raw}},"short");
if(!out.includes("7.945")||!out.includes("7.995")||!out.includes("8.035"))throw Error(out);
if(px(7.945)!=="7.95"||planPx(7.945,{})!=="7.95")throw Error("US/legacy formatter changed");
if(!planBlock({plan:{short:{...raw,grid_status:"unclassified"}}},"short").includes("未核對"))throw Error("unknown not flagged");
if(planBlock({plan:{short:{grid_status:"invalid"}}},"short").includes("SIZE"))throw Error("invalid size");
const z={days_logged:1,plans:1,done:0,signal_days:0,recent:[]};
const v={...z,recent:[{day:"2027-01-04",t:"0700.HK",name:"T",eh:7.995,stop:7.89,t1:8.035,status:"waiting",cohort:"hk_grid_v1"}]};
const DATA={plans:{rules:"rules",min_days:30,min_trades:150,markets:{hk:z,us:z,hk_grid_v1:v}}};
renderPlans();
if(!els.plansum.innerHTML.includes("港股舊版")||!els.plansum.innerHTML.includes("獨立樣本")||!els.planrecent.innerHTML.includes("7.995"))throw Error("cohort UI");
"""
    subprocess.run(["node","-e",js],check=True,capture_output=True,text=True)
