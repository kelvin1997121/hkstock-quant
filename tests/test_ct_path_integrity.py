"""Prospective ct path evidence only; no old plan or statistics changes."""
import copy
from datetime import date, timedelta
import pandas as pd
import pytest
from hkstock import paper, plans, plans_daily

START = date(2027, 1, 4)


def fixture(m):
    days, d = [], START + timedelta(days=1)
    while len(days) < 10:
        if paper.is_trading(m, d):
            days.append(d)
        d += timedelta(days=1)
    def frame(rows):
        return pd.DataFrame(rows, index=pd.to_datetime(days), columns=[
            "Open", "High", "Low", "Close", "Dividends", "Stock Splits"], dtype=float)
    t = "0001.HK" if m == "hk" else "AAPL"
    stock = frame([[100,101,99,100,0,0], [100,111,99,110,1,0], [120,121,119,120,0,0]]
                  + [[120,121,119,120,0,0] for _ in days[3:]])
    ix = frame([[100,101,99,100,0,0],[100,111,99,110,0,0],[110,121,109,120,0,0]]
               + [[120,121,119,120,0,0] for _ in days[3:]])
    etf = frame([[100,101,99,100,0,0] for _ in days])
    b = paper.Bars({t:stock,paper.INDEX[m]:ix,paper.BENCH_ETF[m]:etf})
    e = {"plans":[{"t":t,"eh":100.,"el":95.,"stop":80.,"t1":120.,"t2":130.}]}
    if m == "hk":
        e["cohort"] = "hk_grid_v1"
    log = {m:{START.isoformat():e}}
    now = paper.finished_at(m, days[-1]) + timedelta(minutes=1)
    return b,days,t,log,now


def score(b, m, log, st, now):
    return plans.score(log,m,now,download=lambda *a:b,daily=st,start_day=START,receipt_at=now)


def record(b,m,log,st,done,now, later=0):
    plans_daily.note(st,log,m,b,done,START,evaluated_at=now,observed_at=now+timedelta(seconds=later))


@pytest.mark.parametrize("m",["hk","us"])
def test_both_missing_interior_index_waits_and_late_actual_path_records_unchanged_outcome(m):
    b,days,t,lg,now = fixture(m)
    full,good = copy.deepcopy(lg),{}
    assert score(b,m,full,good,now)
    gap=copy.deepcopy(b)
    gap.frames[paper.INDEX[m]]=gap.frames[paper.INDEX[m]].drop(pd.Timestamp(days[1]))
    st={}
    assert score(gap,m,lg,st,now)
    assert lg==full
    assert len(plans_daily.owed(st,lg,m,START))==1
    assert not st[m]["plans"]
    sm=plans_daily.summarise(lg,st,m,START)
    assert sm["signal_days"]==0 and sm["path_integrity_pending"]
    snapshot=copy.deepcopy(lg)
    record(b,m,lg,st,days[-1],now,later=10)
    key=f"{START}|{t}"
    assert lg==snapshot
    assert st[m]["plans"][key]==good[m]["plans"][key]
    r=st[m]["path_receipts"][key]
    assert r["observed_at"]==paper.iso(now+timedelta(seconds=10))
    assert r["evaluated_at"]==paper.iso(now)
    assert r["sessions"]==[d.isoformat() for d in days[:3]]
    assert r["source_sha256"]==good[m]["path_receipts"][key]["source_sha256"]
    assert plans_daily.summarise(lg,st,m,START)["signal_days"]==1
    assert not plans_daily.owed(st,lg,m,START)
    before=copy.deepcopy(st)
    changed=copy.deepcopy(b);changed.frames[t].loc[pd.Timestamp(days[1]),"Dividends"]=1.5
    record(changed,m,lg,st,days[-1],now,later=20)
    assert st==before and lg==snapshot


@pytest.mark.parametrize("m",["hk","us"])
def test_both_missing_stock_etf_rows_and_actions_refuse_to_invent(m):
    b,ds,t,lg,now=fixture(m); st={}
    assert score(b,m,lg,st,now)
    frozen=copy.deepcopy(lg)
    for ticker in (t,paper.BENCH_ETF[m]):
        bad=copy.deepcopy(b)
        bad.frames[ticker]=bad.frames[ticker].drop(pd.Timestamp(ds[1]))
        waiting={}
        record(bad,m,lg,waiting,ds[-1],now)
        assert not waiting[m]["plans"] and plans_daily.owed(waiting,lg,m,START)
        bad=copy.deepcopy(b);bad.frames[ticker].loc[pd.Timestamp(ds[1]),"Dividends"]=float("nan")
        waiting={}
        record(bad,m,lg,waiting,ds[-1],now)
        assert not waiting[m]["plans"]
    bad=copy.deepcopy(b);bad.frames[t].loc[pd.Timestamp(ds[1]),"Dividends"]=2.
    waiting={};record(bad,m,lg,waiting,ds[-1],now)
    assert not waiting[m]["plans"]
    assert lg==frozen


@pytest.mark.parametrize("m",["hk","us"])
def test_both_unexpected_closed_day_and_future_rows(m):
    b,ds,t,lg,now=fixture(m)
    lg[m][START.isoformat()]["plans"][0]["t1"]=400.
    for x in (t,paper.INDEX[m]):
        b.frames[x].loc[:,["Open","High","Low","Close","Dividends"]]=[100,101,99,100,0]
    full=copy.deepcopy(lg); ref={}
    assert score(b,m,full,ref,now)
    weekend=next(ds[0]+timedelta(days=i) for i in range(1,8) if (ds[0]+timedelta(days=i)).weekday()==5)
    bad=copy.deepcopy(b)
    bad.frames[paper.INDEX[m]].loc[pd.Timestamp(weekend)]=[130,131,129,130,0,0]
    bad.frames[paper.INDEX[m]]=bad.frames[paper.INDEX[m]].sort_index()
    wrong={};assert score(bad,m,lg,wrong,now)
    assert lg==full and not wrong[m]["plans"] and weekend.isoformat() not in wrong[m]["sessions"]
    fut=copy.deepcopy(b)
    f=ds[-1]+timedelta(days=7)
    for frame in fut.frames.values():
        frame.loc[pd.Timestamp(f)]=[10000,10001,9999,10000,99,0]
    other={}; x=copy.deepcopy(full); x["evaluated"]={}
    record(fut,m,x,other,ds[-1],now)
    assert other==ref
    old={"sessions":["legacy"],"plans":{"old":{"never":"rewrite"}}}
    raw={m:copy.deepcopy(old),"verdict":{plans_daily.COHORT[m]:{"pass":False,"taken":"then"}}}
    prev=copy.deepcopy(raw)
    record(b,m,full,raw,ds[-1],now)
    assert raw==prev


def test_receipt_tamper_and_unobserved_cash_only_span_hold_verdict():
    m="us"; b,ds,t,log,now=fixture(m); st={}
    assert score(b,m,log,st,now)
    key=f"{START}|{t}"
    baseline=copy.deepcopy(st)
    st[m]["path_receipts"][key]["outcome_sha256"]="0"*64
    assert plans_daily.summarise(log,st,m,START)["signal_days"]==0
    assert plans_daily.summarise(log,st,m,START)["path_integrity_pending"]
    st=baseline
    second=copy.deepcopy(log[m][START.isoformat()])
    o=second["plans"][0]["out"]; second_day=ds[5]
    o["in"],o["out"]=ds[6].isoformat(),ds[7].isoformat()
    # Choose a complete 2-day path from a native observation for an immutable synthetic final outcome.
    rec=second["plans"][0]
    rec["eh"], rec["t1"] = 120., 125.
    b.frames[t].loc[pd.Timestamp(ds[7]), ["Open","High","Low","Close"]] = [125.,126.,124.,125.]
    o["entry"],o["exit"]=120.,125.;o["at_open"]=True;o["idx"]=0.;o["why"]="到目標";o["net"]=round(plans._net(m,120.,125.,0.),5)
    log[m][second_day.isoformat()]=second
    record(b,m,log,st,ds[-1],now)
    assert len(st[m]["plans"])==2
    gap=ds[4].isoformat(); st[m]["sessions"].remove(gap)
    summary=plans_daily.summarise(log,st,m,START)
    assert summary["signal_days"]==2 and summary["path_integrity_pending"] and summary["net"]["t"] is None
    # The first verdict cannot freeze while the calendar span has a gap, even if minima are met.
    old_days,old_trades=plans_daily.MIN_DAYS,plans_daily.MIN_TRADES
    try:
        plans_daily.MIN_DAYS=2;plans_daily.MIN_TRADES=2
        v=plans_daily.build_view(log,st,{m:START},now)
        assert v["markets"]["us_ct_v1"]["verdict"] is None
        assert not st["verdict"]
    finally:
        plans_daily.MIN_DAYS,plans_daily.MIN_TRADES=old_days,old_trades


@pytest.mark.parametrize("m",["hk","us"])
def test_both_malformed_or_revised_observations_do_not_support_frozen_execution(m):
    b,ds,t,lg,now=fixture(m); st={}
    assert score(b,m,lg,st,now) and st[m]["plans"]
    frozen=copy.deepcopy(lg)
    for ticker in (t,paper.INDEX[m],paper.BENCH_ETF[m]):
        bad=copy.deepcopy(b);bad.frames[ticker].loc[pd.Timestamp(ds[1]),["High","Low"]]=[1.,999.]
        parked={};record(bad,m,lg,parked,ds[-1],now)
        assert not parked[m]["plans"]
    for day,ohlc in ((ds[0],[200.,201.,199.,200.]),        # no possible 100 fill
                     (ds[0],[105.,111.,99.,100.]),         # intraday, not frozen at-open
                     (ds[1],[100.,111.,70.,110.]),         # stop hit before frozen exit
                     (ds[2],[110.,119.,109.,118.]),        # target never reached on exit day
                     (ds[2],[125.,126.,124.,125.])):       # different opening target fill
        bad=copy.deepcopy(b);bad.frames[t].loc[pd.Timestamp(day),["Open","High","Low","Close"]]=ohlc
        parked={};record(bad,m,lg,parked,ds[-1],now)
        assert not parked[m]["plans"] and lg==frozen
    duplicate=copy.deepcopy(b)
    f=duplicate.frames[paper.INDEX[m]]
    duplicate.frames[paper.INDEX[m]]=pd.concat([f,f.loc[[pd.Timestamp(ds[1])]]]).sort_index()
    parked={};record(duplicate,m,lg,parked,ds[-1],now)
    assert not parked.get(m,{}).get("plans",{}) and lg==frozen


@pytest.mark.parametrize("m",["hk","us"])
def test_both_scheduled_validity_prior_attempt_and_exact_exit_rules(m):
    b,ds,t,lg,now=fixture(m)
    # Gap first day: no entry. Second day fills at open, next day targets.
    b.frames[t].loc[pd.Timestamp(ds[0]),["Open","High","Low","Close"]]=[110.,112.,109.,111.]
    st={};assert score(b,m,lg,st,now) and st[m]["plans"]
    out=lg[m][START.isoformat()]["plans"][0]["out"];assert out["in"]==ds[1].isoformat()
    revised=copy.deepcopy(b);revised.frames[t].loc[pd.Timestamp(ds[0]),["Open","High","Low","Close"]]=[100.,101.,99.,100.]
    empty={};record(revised,m,lg,empty,ds[-1],now);assert not empty[m]["plans"]
    missing=copy.deepcopy(b);missing.frames[t]=missing.frames[t].drop(pd.Timestamp(ds[0]))
    empty={};record(missing,m,lg,empty,ds[-1],now);assert not empty[m]["plans"]
    # Native legacy simulation can compress its first 3 sessions when all are missing. Do not
    # change that frozen trade, but never accept its fourth scheduled day as eligible ct fill.
    far,ds,t,farlog,now=fixture(m)
    add=[];d=ds[-1]+timedelta(days=1)
    while len(add)<5:
        if paper.is_trading(m,d):add.append(d)
        d+=timedelta(days=1)
    for f in far.frames.values():
        for d in add:f.loc[pd.Timestamp(d)]=[120.,121.,119.,120.,0.,0.]
    far.frames[t]=far.frames[t].drop(pd.to_datetime(ds[:3]))
    far.frames[t].loc[pd.Timestamp(ds[3]),["Open","High","Low","Close"]]=[100.,101.,99.,100.]
    far.frames[t].loc[pd.Timestamp(ds[4]),["Open","High","Low","Close"]]=[120.,121.,119.,120.]
    later=paper.finished_at(m,add[-1])+timedelta(minutes=1)
    parked={};assert score(far,m,farlog,parked,later)
    f=farlog[m][START.isoformat()]["plans"][0]["out"]
    assert f["status"]=="done" and f["final"] and f["in"]==ds[3].isoformat()
    assert not parked[m]["plans"] and plans_daily.owed(parked,farlog,m,START)
    # Generate valid stop/target tie and gap-stop from real simulate; candidate must keep these.
    for mode in ("tie","gap_stop","intraday_then_target","at_open_gap_target","expiry"):
        bb,dd,tt,ll,nn=fixture(m)
        rec=ll[m][START.isoformat()]["plans"][0]
        if mode=="tie":
            bb.frames[tt].loc[pd.Timestamp(dd[0]),["Open","High","Low","Close"]]=[100.,125.,70.,100.]
        elif mode=="gap_stop":
            bb.frames[tt].loc[pd.Timestamp(dd[1]),["Open","High","Low","Close"]]=[75.,77.,70.,75.]
        elif mode=="intraday_then_target":
            bb.frames[tt].loc[pd.Timestamp(dd[0]),["Open","High","Low","Close"]]=[110.,125.,99.,110.]
        elif mode=="at_open_gap_target":
            bb.frames[tt].loc[pd.Timestamp(dd[2]),["Open","High","Low","Close"]]=[125.,126.,124.,125.]
        else:
            rec["t1"]=400.
        before=copy.deepcopy(ll);plans.score(before,m,nn,download=lambda *a:bb)
        ss={};assert score(bb,m,ll,ss,nn) and ll==before and ss[m]["plans"],mode
        outcome=ll[m][START.isoformat()]["plans"][0]["out"]
        assert outcome["why"]==("止蝕" if mode in ("tie","gap_stop") else "到期" if mode=="expiry" else "到目標"),mode
        if mode=="intraday_then_target":
            assert outcome["at_open"] is False and outcome["out"]>outcome["in"]


@pytest.mark.parametrize("m",["hk","us"])
def test_both_dividend_denominator_uses_exact_verified_previous_session(m):
    b,ds,t,lg,now=fixture(m)
    etf=paper.BENCH_ETF[m]
    for d in ds[:4]:
        b.frames[t].loc[pd.Timestamp(d),["High","Low","Open","Close","Dividends"]]=[101.,99.,100.,100.,0.]
    b.frames[t].loc[pd.Timestamp(ds[4]),["Open","High","Low","Close"]]=[120.,121.,119.,120.]
    b.frames[etf].loc[pd.Timestamp(ds[4]),"Dividends"]=10.
    st={};assert score(b,m,lg,st,now) and st[m]["plans"]
    assert ds[4].weekday()==0 and ds[3].weekday()==4
    key=f"{START}|{t}";original=copy.deepcopy(st)
    sunday=ds[4]-timedelta(days=1)
    partial=copy.deepcopy(b)
    partial.frames[etf].loc[pd.Timestamp(sunday)]=[float("nan"),float("nan"),float("nan"),1000.,0.,0.]
    partial.frames[etf]=partial.frames[etf].sort_index()
    parked={};record(partial,m,lg,parked,ds[-1],now)
    assert not parked[m]["plans"]
    # Even when called directly the dividend routine uses Friday's actual close, never Sunday.
    for at_open in (True,False):
        assert plans_daily._index_moves(b,m,ds[0],ds[4],ds[:5],at_open)==plans_daily._index_moves(partial,m,ds[0],ds[4],ds[:5],at_open)
    blank=copy.deepcopy(b)
    blank.frames[etf].loc[pd.Timestamp(sunday)]=[float("nan")]*4+[0.,0.]
    blank.frames[etf]=blank.frames[etf].sort_index()
    retry={};record(blank,m,lg,retry,ds[-1],now)
    assert retry[m]["plans"][key]==original[m]["plans"][key]
    assert retry[m]["path_receipts"][key]["source_sha256"]==original[m]["path_receipts"][key]["source_sha256"]


@pytest.mark.parametrize("m",["hk","us"])
def test_both_cash_receipts_require_complete_native_replay(m):
    b,ds,t,log,now=fixture(m)
    # Valid zero-trade signal days with complete observed source: unfilled, void, split.
    for status in ("unfilled","void","split"):
        bb=copy.deepcopy(b);lg=copy.deepcopy(log)
        bb.frames[t].loc[:,["Open","High","Low","Close","Dividends"]]=[110.,111.,109.,110.,0.]
        if status=="void":
            bb.frames[t].loc[pd.Timestamp(ds[0]),["Open","High","Low","Close"]]=[75.,76.,74.,75.]
        if status=="split":
            bb.frames[t].loc[pd.Timestamp(ds[0]),"Stock Splits"]=2.
        frozen=copy.deepcopy(lg);assert plans.score(frozen,m,now,download=lambda *a:bb)
        st={};assert score(bb,m,lg,st,now) and lg==frozen
        out=lg[m][START.isoformat()]["plans"][0]["out"]
        assert out["status"]==status and out["final"] and not st[m]["plans"]
        key=f"{START}|{t}";r=st[m]["cash_receipts"][key]
        assert r["status"]==status and r["sessions"]
        s=plans_daily.summarise(lg,st,m,START)
        assert s["signal_days"]==1 and s[status]==1 and not s["path_integrity_pending"]
        assert not plans_daily.owed(st,lg,m,START)
        before=copy.deepcopy(st);record(bb,m,lg,st,ds[-1],now,later=10);assert st==before
        invalid=copy.deepcopy(st);invalid[m]["cash_receipts"][key]["plan_sha256"]="0"*64
        assert plans_daily.summarise(lg,invalid,m,START)["path_integrity_pending"]
    # Actual old legacy bug: after losing three early stock bars, first available days all above the
    # entry limit, so the frozen plan says unfilled. Complete source shows Jan5 really did fill.
    bb=copy.deepcopy(b)
    bb.frames[t].loc[:,["Open","High","Low","Close","Dividends"]]=[110.,111.,109.,110.,0.]
    bb.frames[t].loc[pd.Timestamp(ds[0]),["Open","High","Low","Close"]]=[100.,101.,99.,100.]
    bb.frames[paper.INDEX[m]].loc[:,["Open","High","Low","Close"]]=[120.,121.,119.,120.]
    add=[];d=ds[-1]+timedelta(days=1)
    while len(add)<5:
        if paper.is_trading(m,d):add.append(d)
        d+=timedelta(days=1)
    for fr in bb.frames.values():
        for d in add:fr.loc[pd.Timestamp(d)]=[110.,111.,109.,110.,0.,0.]
    bb.frames[paper.INDEX[m]].loc[:,["Open","High","Low","Close"]]=[120.,121.,119.,120.]
    later=paper.finished_at(m,add[-1])+timedelta(minutes=1)
    true=copy.deepcopy(log);assert plans.score(true,m,later,download=lambda *a:bb)
    assert true[m][START.isoformat()]["plans"][0]["out"]["status"]=="done"
    broken=copy.deepcopy(bb);broken.frames[t]=broken.frames[t].drop(pd.to_datetime(ds[:3]))
    fake=copy.deepcopy(log); st={}
    assert score(broken,m,fake,st,later)
    original=copy.deepcopy(fake)
    out=fake[m][START.isoformat()]["plans"][0]["out"]
    assert out["status"]=="unfilled" and out["final"]
    assert not st[m]["cash_receipts"] and len(plans_daily.owed(st,fake,m,START))==1
    assert plans_daily.summarise(fake,st,m,START)["signal_days"]==0
    assert plans_daily.summarise(fake,st,m,START)["path_integrity_pending"]
    record(bb,m,fake,st,add[-1],later,later=15)
    assert not st[m]["cash_receipts"] and fake==original and plans_daily.owed(st,fake,m,START)
    # If a later receipt confirms (rather than contradicts) the exact final cash status, it may
    # validate it prospectively before verdict while keeping the outcome unchanged.
    consistent=copy.deepcopy(bb);consistent.frames[t].loc[pd.Timestamp(ds[0]),["Open","High","Low","Close"]]=[110.,111.,109.,110.]
    # Native baseline in broken sample uses day8.., same constant prices as recovered full sample.
    record(consistent,m,fake,st,add[-1],later,later=20)
    assert st[m]["cash_receipts"][f"{START}|{t}"]["observed_at"]==paper.iso(later+timedelta(seconds=20))
    assert fake==original and not plans_daily.owed(st,fake,m,START)


@pytest.mark.parametrize("m",["hk","us"])
def test_both_empty_selection_is_unknown_not_signal_or_skip(m):
    b,ds,t,lg,now=fixture(m)
    signal=START
    logged=paper.finished_at(m,signal)+timedelta(minutes=1)
    public={"asof":signal.isoformat(),"updated":paper.hkt_str(logged),"session":"收市後",
            "market":{"key":m,"evaluation_asof":signal.isoformat(),"evaluation_universe":[t]},
            "stocks":{t:{"short_score":None}},"short":[],"tech":[]}
    e={"logged":paper.iso(logged),"plans":[],"regime":None}
    if m=="hk":e["cohort"]="hk_grid_v1"
    emptylog={m:{signal.isoformat():e}}
    st={}
    plans_daily.note_selection(st,emptylog,m,public,logged,START)
    receipt=copy.deepcopy(st[m]["selection_receipts"][signal.isoformat()])
    assert receipt["status"]=="unknown-empty-selection"
    s=plans_daily.summarise(emptylog,st,m,START)
    assert s["signal_days"]==0 and s["days_logged"]==1 and s["selection_integrity_pending"] and s["path_integrity_pending"]
    changed={**public,"updated":paper.hkt_str(logged+timedelta(minutes=1))}
    plans_daily.note_selection(st,emptylog,m,changed,logged+timedelta(minutes=1),START)
    assert st[m]["selection_receipts"][signal.isoformat()]==receipt
    # Missing typed list/metadata cannot masquerade as a genuine empty decision or be backfilled.
    other={};bad=copy.deepcopy(public);del bad["tech"]
    plans_daily.note_selection(other,emptylog,m,bad,logged,START)
    assert not other[m]["selection_receipts"]
    assert plans_daily.summarise(emptylog,other,m,START)["selection_integrity_pending"]
    # Existing all-invalid recorded plans are excluded as before, not treated as unknown empty input.
    invalid=copy.deepcopy(emptylog);invalid[m][signal.isoformat()]["plans"]=[{"t":"X","out":{"status":"invalid","final":True}}]
    s=plans_daily.summarise(invalid,other,m,START)
    assert s["invalid"]==1 and s["signal_days"]==0 and not s["selection_integrity_pending"]


@pytest.mark.parametrize("m",["hk","us"])
def test_both_filled_receipt_binds_entire_frozen_plan(m):
    b,ds,t,lg,now=fixture(m);st={}
    assert score(b,m,lg,st,now)
    key=f"{START}|{t}"
    assert st[m]["path_receipts"][key]["plan_sha256"]==plans_daily._digest(lg[m][START.isoformat()]["plans"][0])
    assert plans_daily.summarise(lg,st,m,START)["signal_days"]==1
    original=copy.deepcopy(st)
    lg[m][START.isoformat()]["plans"][0]["t1"]=400.
    sm=plans_daily.summarise(lg,st,m,START)
    assert sm["signal_days"]==0 and sm["path_integrity_pending"] and st==original
    # The receipt remains immutable; an inconsistent record is not reissued or overwritten.
    record(b,m,lg,st,ds[-1],now,later=30)
    assert st==original
