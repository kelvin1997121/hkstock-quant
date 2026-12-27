"""Valuation must use valid quotes at all four dashboard paths and keep receipt provenance separate."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js required for dashboard check")
def test_valuation_receipts_quote_validity_and_render_paths():
    html = (Path(__file__).resolve().parents[1] / "docs" / "index.html").read_text(encoding="utf-8")
    valuation = html.split("// ---------------------------------------------------------------- valuation", 1)[1].split("// position size:", 1)[0]
    valuation = valuation.split("\n", 1)[1]
    card = "function pickCard" + html.split("function pickCard", 1)[1].split("// stale-data warning", 1)[0]
    holdings = html.split("// ---------------------------------------------------------------- holdings", 1)[1].split("// ---------------------------------------------------------------- simulated account", 1)[0].split("\n", 1)[1]
    js = """
const q = {name:"Test", theme:"Test", close:50, stale:false, suspended:false, plan:{long:{},short:{}}};
const p = {...q, ticker:"0001.HK", score:90, rsi:60, ret1:0, ret5:0, ret20:0, spark:[]};
const r = {eps:5, day:"2020-01-01", v:5, target:100, up:0.1, n:2, theme:"Test"};
const v = {stocks:{"0001.HK":r}, market_pe:16.4,payout:{hk:.4,us:.6},cyclical:[],levels:[[3,"平"],[9,"合理"],[16,"貴"],[null,"極貴"]],
 curve:Array.from({length:91},(_,i)=>[i-30,Math.exp(i/50),Math.exp(i/20)])};
const hk={stocks:{"0001.HK":q},short:[p],long:[],themes:[],regime:{score:0},market:{name:"HK"}};
const DATA={val:v,hk}, PICK={},LIVE={}, els={valpick:{value:"all"}, hin:{value:"0001 10 40"}};
const $=id=>els[id]??=( {value:"",innerHTML:""} );
const localStorage={setItem(){}}, esc=x=>String(x), cls=()=>"", num=(x,d=1)=>Number(x).toFixed(d),
 pct=(x,d=1)=>(Number(x)*100).toFixed(d)+"%", planBlock=()=>"", spark=()=>"",tcCode=t=>t;
""" + valuation + card + holdings + """
const checks = [];
const check=(name,ok)=>checks.push([name,!!ok]);
const base=valueOf("0001.HK",q.close,q);
check("valid quote",Number.isFinite(base.pe)&&Number.isFinite(base.g));
check("legacy receipt unknown",base.receipt.includes("未有可靠記錄")&&!base.receipt.includes("2020"));
r.received_at="2026-12-27T18:15:00+08:00";
const stamped=valueOf("0001.HK",q.close,q);
check("receipt not publication",stamped.receipt.includes("接收(HKT)")&&stamped.receipt.includes("唔等於分析員預測發佈日期"));
check("receipt no arithmetic change",base.pe===stamped.pe&&base.g===stamped.g&&base.label===stamped.label);
r.attempt_status="fx_unavailable";
check("FX failure provenance",valuationReceipt(r).includes("匯率未齊"));
r.attempt_status="fetch_failed";
check("fetch failure provenance",valuationReceipt(r).includes("讀取失敗"));
const refused=x=>x.label==="計唔到"&&!Object.hasOwn(x,"pe");
check("stale quote",refused(valueOf("0001.HK",50,{stale:true})));
check("suspended quote",refused(valueOf("0001.HK",50,{suspended:true})));
check("nan price",refused(valueOf("0001.HK",NaN,q)));
check("infinite price",refused(valueOf("0001.HK",Infinity,q)));
check("zero price",refused(valueOf("0001.HK",0,q)));
for (const eps of [NaN,Infinity,0,-5,Number.MIN_VALUE]) {
  r.eps=eps;
  check("bad EPS "+eps,refused(valueOf("0001.HK",50,q)));
}
r.eps=5;
q.stale=true;
renderValues(hk);
check("table rejects stale and omits upside",els.valtab.innerHTML.includes("現價無效、未齊或停牌")&&!els.valtab.innerHTML.includes("100.0%"));
check("table receipt",els.valtab.innerHTML.includes("唔等於分析員預測發佈日期"));
check("candidate card rejects stale canonical quote",pickCard(p,"short",q).includes("現價無效、未齊或停牌"));
check("holding notes stale",holdingNotes(q,{ticker:"0001.HK",pl:0}).some(([c,t])=>t.includes("估值:計唔到")));
renderHoldings();
check("holdings label refuses stale",els.hout.innerHTML.includes('估值 <b class="">計唔到</b>'));
check("holdings receipt",els.hout.innerHTML.includes("唔等於分析員預測發佈日期"));
q.stale=false;
renderValues(hk);
check("valid table target upside preserved",els.valtab.innerHTML.includes("100%"));
check("valid card unchanged score",pickCard(p,"short",q).includes("90分"));
check("valid quote restored",valueOf("0001.HK",q.close,q).pe===base.pe);
console.log(JSON.stringify(checks));
"""
    checks = json.loads(subprocess.run(["node", "-e", js], check=True, capture_output=True, text=True).stdout)
    assert len(checks) == 25
    assert not [name for name, passed in checks if not passed]
    # The production render path supplies the canonical stock row, not a
    # candidate summary which does not carry stale/suspended markers.
    for pool, kind in [("d.short", "short"), ("tech", "short"), ("d.long", "long")]:
        assert f'{pool}.map(p => pickCard(p, "{kind}", d.stocks[p.ticker] || p))' in html
