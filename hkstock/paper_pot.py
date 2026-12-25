"""小倉: a small virtual pot that copies the simulated account's new trades, set against buying VOO.

It decides nothing and places no orders. `paper.update` hands the simulated account over after every run
and this replays the account's own fills, dividends and splits, session by session. The rules were fixed
on 2026-12-26, before the first session that counts:
  - Starts at the open of 2026-12-28 with HK$34,000 of pretend money. Only what the account buys from
    then on is copied, not what it already held.
  - A buy is copied at the account's fill price: as many shares (whole board lots in Hong Kong) as
    HK$11,000 pays for, at most three stocks at once, nothing added to a stock already held. A buy that
    cannot be copied is listed with the reason.
  - When the account sells part of a holding the pot sells the same part, rounded down to whole lots;
    when the account is out of a stock, so is the pot.
  - The account's stop applies, but never more than 8% below the purchase price. Where the account's is
    wider the pot sells at its own, checked on the daily bars the way the account checks its stops.
  - Once a session ends with the pot HK$6,800 or more down it opens nothing new, for good. What it still
    holds is sold when the account sells.
  - Fees approximate Interactive Brokers' fixed pricing; currency conversion is not charged.
  - The yardstick is the same HK$34,000 put into VOO at its first open: one fee, dividends after 30% tax.

Both files are written by GitHub Actions only. data/paper_pot_state.json is the pot after the account's
last finished session, kept so that a published result stays put when Yahoo restates old prices.
docs/paper_pot.json is what the page shows, sessions in progress included. If the state is lost the pot
is rebuilt from the account's records, which is exact unless one of its stocks has split since.
"""
from __future__ import annotations

import copy
import math
from datetime import date, datetime, timedelta

from . import paper

STATE, VIEW = paper.DATA / "paper_pot_state.json", paper.DOCS / "paper_pot.json"
START = date(2026, 12, 28)
CAPITAL = 34_000.0
PER_TRADE = 11_000.0      # value bought per trade, before fees
MAX_POSITIONS = 3
STOP_CAP = 0.08
HALT_LOSS = 6_800.0
FIRST_LOOK, MIN_TRADES = "2027-02-04", 20
BENCH = "VOO"
AUTO = ("止蝕", "到目標")   # why the account sold when a price level did it; any other fill was an order
RULES = (f"虛擬資金 {CAPITAL:,.0f} 港元,由 {START} 開市起計。模擬倉之後每張新買單成交,小倉就用同一個價買,"
         f"每單最多 {PER_TRADE:,.0f} 港元,同時最多 {MAX_POSITIONS} 隻,已經有嘅唔加注;模擬倉沽幾多成,小倉就沽幾多成。"
         f"止蝕跟模擬倉,但最闊係買入價下面 {STOP_CAP:.0%}。累計蝕到 {HALT_LOSS:,.0f} 港元就停手,唔再開新倉,手上嘅照跟模擬倉沽。"
         f"費用按盈透證券(IB)收費估算,未計換匯費。比較對象係同一日用同樣資金全部買 {BENCH},計埋一次手續費同扣稅後股息。")


def fee(m: str, shares: int, value: float) -> float:
    """Approximate Interactive Brokers fixed pricing, in the trade's own currency."""
    if m == "hk":      # commission, stamp duty, SFC and AFRC levies
        return max(18.0, value * 0.0008) + math.ceil(value * 0.001) + value * (0.000027 + 0.0000015)
    return max(1.0, 0.005 * shares)


def new_state(start: str) -> dict:
    return {"through": start, "cash": CAPITAL, "fees": 0.0, "halted": None,
            "system": {},                # shares the account itself holds, to know what part it sells
            "positions": {}, "trades": [], "skipped": [], "history": {}}


# ---------------------------------------------------------------- replaying the account
def _buy(st: dict, f: dict, d: date, fx: float, lot: int) -> None:
    t, m = f["ticker"], paper.market_of(f["ticker"])
    unit = f["price"] * lot * fx         # the least that can be bought, in HKD
    cost = lambda n: (n * f["price"] + fee(m, n, n * f["price"])) * fx
    n, why = 0, "現金唔夠"
    if st["halted"]:
        why = "已經停手"
    elif t in st["positions"]:
        why = "已經有貨,唔加注"
    elif len(st["positions"]) >= MAX_POSITIONS:
        why = f"已經有 {MAX_POSITIONS} 隻"
    elif unit > PER_TRADE:
        why = f"{'一手' if m == 'hk' else '一股'}要 {unit:,.0f} 港元,超過每單上限"
    else:
        n = int(PER_TRADE // unit) * lot
        while n and cost(n) > st["cash"]:
            n -= lot
    if not n:
        st["skipped"].append({"date": d.isoformat(), "ticker": t, "why": why})
        return
    st["cash"] -= cost(n)
    st["fees"] += fee(m, n, n * f["price"]) * fx
    st["positions"][t] = {"shares": n, "entry": f["price"], "cap": f["price"] * (1 - STOP_CAP), "opened": d.isoformat(),
                          "spent": cost(n), "got": 0.0,       # HKD paid, and HKD back so far from part sales and dividends
                          "sold": 0, "sold_for": 0.0}         # shares sold so far, and their value in local currency


def _sell(st: dict, t: str, n: int, price: float, d: date, fx: float, why: str) -> None:
    p, m = st["positions"][t], paper.market_of(t)
    charge = fee(m, n, n * price)
    net = (n * price - charge) * fx
    st["cash"] += net
    st["fees"] += charge * fx
    p["got"] += net
    p["sold"] += n
    p["sold_for"] += n * price
    p["shares"] -= n
    if not p["shares"]:
        del st["positions"][t]
        st["trades"].append({"ticker": t, "opened": p["opened"], "closed": d.isoformat(), "shares": p["sold"],
                             "entry": p["entry"], "exit": p["sold_for"] / p["sold"], "pnl_hkd": p["got"] - p["spent"],
                             "pnl_pct": p["got"] / p["spent"] - 1, "why": why})


def _follow(st: dict, f: dict, d: date, lots: dict) -> None:
    """Copy one fill of the account."""
    t, m = f["ticker"], paper.market_of(f["ticker"])
    fx, lot = (1.0, lots[t]) if m == "hk" else (f["fx"], 1)
    held = st["system"].get(t, 0)
    if f["side"] == "buy":
        st["system"][t] = held + f["shares"]
        if d >= START:
            _buy(st, f, d, fx, lot)
        return
    st["system"][t] = held - f["shares"]
    p = st["positions"].get(t)
    if p:
        n = p["shares"] if f["shares"] >= held else p["shares"] * f["shares"] // held // lot * lot
        if n:
            _sell(st, t, n, f["price"], d, fx, f["why"] if f["why"] in AUTO else "跟模擬倉沽")


def _corporate_action(st: dict, x: dict) -> None:
    t, p = x["ticker"], st["positions"].get(x["ticker"])
    if x["kind"] == "split":
        st["system"][t] = int(round(st["system"][t] * x["ratio"]))
        if p:
            for k in ("shares", "sold"):
                p[k] = int(round(p[k] * x["ratio"]))
            for k in ("entry", "cap"):
                p[k] /= x["ratio"]
    elif p:
        net = x["net_hkd"] * p["shares"] / x["shares"]      # what the account was credited, scaled down
        st["cash"] += net
        p["got"] += net


def _last(bars, t: str, m: str, d: date) -> float:
    """HKD price of one share at the latest close known when session (m, d) ends."""
    if paper.market_of(t) == "hk":
        return bars.last_close(t, d)[0]
    # New York only opens after Hong Kong has closed
    return bars.last_close(t, d if m == "us" else d - timedelta(days=1))[0] * bars.fx(d)


def step(st: dict, session: tuple, account: dict, bars, lots: dict) -> None:
    """One session of the account, in the account's own order: dividends and splits, orders, stops and targets."""
    open_t, m, d = session
    ours = lambda rows: [r for r in rows if r["date"] == d.isoformat() and paper.market_of(r["ticker"]) == m]
    for x in ours(account.get("dividends") or []):
        _corporate_action(st, x)
    fills = ours(account["fills"])
    for f in fills:
        if f["why"] not in AUTO:
            _follow(st, f, d, lots)
    stopped = {f["ticker"]: f["price"] for f in fills if f["why"] == "止蝕"}
    for t, p in list(st["positions"].items()):
        b = bars.get(t, d) if paper.market_of(t) == m else None
        if b and b["l"] <= p["cap"]:
            own, theirs = min(b["o"], p["cap"]) * (1 - paper.SLIP[m]), stopped.get(t, 0.0)
            # the higher of the two stops is met first, and is the one that got the better price
            _sell(st, t, p["shares"], max(own, theirs), d, bars.fx(d) if m == "us" else 1.0,
                  "止蝕" if theirs >= own else f"止蝕({STOP_CAP:.0%})")
    for f in fills:
        if f["why"] in AUTO:
            _follow(st, f, d, lots)
    st["through"] = paper.iso(open_t)
    if d >= START:
        total = st["cash"] + sum(p["shares"] * _last(bars, t, m, d) for t, p in st["positions"].items())
        st["history"][d.isoformat()] = round(total, 2)
        if not st["halted"] and total <= CAPITAL - HALT_LOSS:
            st["halted"] = d.isoformat()


def advance(state: dict, final: dict, live: dict, bars, lots: dict, now: datetime) -> tuple[dict, dict]:
    """(pot after the account's last finished session, to save; pot as it stands, sessions in progress included)."""
    st = copy.deepcopy(state)
    done = paper.parse_t(final["through"])
    for s in paper.sessions(paper.parse_t(st["through"]), done):
        step(st, s, final, bars, lots)
    current = copy.deepcopy(st)
    for s in paper.sessions(done, now):
        step(current, s, live, bars, lots)
    return st, current


# ---------------------------------------------------------------- page view
def voo_values(bars, first: date | None, days: list[date]) -> list[float]:
    """What the same money would be worth on each day had it all gone into VOO at its open on `first`.
    Worked out afresh every time: Yahoo restates both ends alike if VOO splits."""
    if first is None:
        return [CAPITAL] * len(days)
    f = bars.frames[BENCH]
    paid = [(ts.date(), amt) for ts, amt in f["Dividends"].items() if amt > 0] if "Dividends" in f else []
    keep = 1 - paper.DIV_TAX["us"]
    shares = (CAPITAL / bars.fx(first) - fee("us", 0, 0.0)) / bars.get(BENCH, first)["o"]
    return [CAPITAL if d < first else
            shares * (bars.last_close(BENCH, d)[0] + keep * sum(a for x, a in paid if first < x <= d)) * bars.fx(d)
            for d in days]


def view(st: dict, account: dict, bars, now: datetime) -> dict:
    nm = paper.names()
    named = lambda row: {**row, "name": nm.get(row["ticker"], row["ticker"])}
    past = paper.sessions(paper.parse_t(account["start"]), now)
    _, m, d = past[-1]
    first = next((s[2] for s in past if s[1] == "us" and s[2] >= START and bars.get(BENCH, s[2])), None)
    rows = []
    for t, p in sorted(st["positions"].items()):
        worth, theirs = p["shares"] * _last(bars, t, m, d), account["positions"].get(t, {})
        pnl = worth + p["got"] - p["spent"]
        fx = bars.fx(d) if paper.market_of(t) == "us" else 1.0
        rows.append(named({"ticker": t, "shares": p["shares"], "entry": round(p["entry"], 4),
                           "last": round(worth / p["shares"] / fx, 4), "value_hkd": round(worth, 2),
                           "pnl_hkd": round(pnl, 2), "pnl_pct": round(pnl / p["spent"], 4), "opened": p["opened"],
                           "stop": round(max(p["cap"], theirs.get("stop") or 0.0), 4), "target": theirs.get("target")}))
    days = sorted(st["history"])
    line = voo_values(bars, first, [date.fromisoformat(k) for k in days])
    history = [[k, st["history"][k], round(v, 2)] for k, v in zip(days, line)]
    equity, voo = history[-1][1:] if history else (CAPITAL, CAPITAL)
    return {"updated": paper.hkt_str(now), "start": START.isoformat(), "capital": CAPITAL, "first_look": FIRST_LOOK,
            "min_trades": MIN_TRADES, "halt_loss": HALT_LOSS, "rules": RULES, "equity": equity, "voo": voo,
            "ret": round(equity / CAPITAL - 1, 4), "voo_ret": round(voo / CAPITAL - 1, 4), "cash": round(st["cash"], 2),
            "fees": round(st["fees"], 2), "halted": st["halted"], "positions": rows,
            "trades": [named({**t, "exit": round(t["exit"], 4), "pnl_hkd": round(t["pnl_hkd"], 2),
                              "pnl_pct": round(t["pnl_pct"], 4)}) for t in reversed(st["trades"])],
            "skipped": [named(x) for x in reversed(st["skipped"])], "history": history}


def update(final: dict, live: dict, bars, now: datetime) -> dict:
    """Bring the pot up to date with the account: `final` after its last finished session, `live` as it stands."""
    state = paper.read_json(STATE, None) or new_state(final["start"])
    missing = [t for t in (BENCH, "HKD=X", *state["positions"]) if bars.last_close(t)[0] is None]
    if missing:                          # valuing without them would put a wrong point on the record
        raise RuntimeError(f"no price for {', '.join(missing)}")
    state, current = advance(state, final, live, bars, paper.read_json(paper.LOTS, {}), now)
    out = view(current, live, bars, now)
    paper.write_json(STATE, state)
    paper.write_json(VIEW, out, compact=True)
    return out
