"""Runs research/PREREG_2026-12-29_reasons.md exactly. Do not change definitions here without a new pre-registration.

  python -m research.test_short_strategies fetch    # the S&P 500 and the VIX, if not there yet
  python -m research.train_system fetch             # US stocks 1999 to 2020, 450 MB
  python -m research.github_us fetch                # all US shares and funds of today, 480 MB (needs pyarrow)
  python -m research.flow_rules fetch               # prices around the exchange offers, report dates, VIX3M, 650 MB
  python -m research.flow_rules first               # the first period, and the real funds
  python -m research.flow_rules second              # once: the later period of those that passed the first
"""
from __future__ import annotations

import io
import json
import re
import sqlite3
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from research import github_us as us
from research import test_short_strategies as earlier
from research import train_system as base

CACHE, OUT = base.CACHE, Path(__file__).parent / "results_2026-12-29.json"
POT, GATE, PASS, charge = us.POT, base.GATE, base.PASS, us.charge
DAILY = "https://raw.githubusercontent.com/eliangcs/pystock-data/master/"                     # NYSE and Nasdaq, 2009 to March 2017
FIVE = "https://raw.githubusercontent.com/plotly/datasets/master/all_stocks_5yr.csv"         # S&P 500 stocks, 2013 to 2018
VIXES = "https://raw.githubusercontent.com/jiaren19/market-data/main/data/%5E{}.csv"          # from 2015
REPORTS = "https://pypi.org/pypi/stocks-earnings-dates/0.1.9/json"                            # days of SEC form 8-K, item 2.02
NAMES = {"Q": "換股分拆，少過 100 股唔使抽籤", "T1": "月尾三日轉揸長債", "T2": "月尾三日轉揸三倍長債", "R": "股票跑贏先喺月尾轉長債",
         "E": "業績前撈跌得最多嘅股", "V": "恐慌指數平靜時沽波幅", "J": "年尾買全年跌得最多嘅股", "O": "三倍納指只揸過夜"}
PERIOD = {"Q": (("2006-10-02", "2016-12-30"), ("2017-01-03", "2026-12-24")),
          "T1": (("2002-08-30", "2018-12-31"), ("2018-12-31", "2026-11-30")),
          "T2": (("2009-04-30", "2018-12-31"), ("2018-12-31", "2026-11-30")),
          "R": (("2002-08-30", "2018-12-31"), ("2018-12-31", "2026-11-30")),
          "E": (("2005-01-03", "2013-12-31"), ("2014-01-02", "2025-11-19")),
          "V": (("2018-03-01", "2022-06-30"), ("2022-07-01", "2026-12-24")),
          "J": (("2001-01-02", "2013-02-28"), ("2013-03-01", "2026-12-24")),
          "O": (("2010-02-12", "2018-12-31"), ("2019-01-02", "2026-12-24"))}
SEAM = ("2020-10-16", "2020-10-19")                      # the older file of US stocks ends, the newer one takes over
BUY, SELL, ODD = 5, 8, 99                                # sessions before the last day to hand in, and after it; an odd lot
SLOTS = 5

# parent, shares received, last session to hand the parent in, how many are received for one, file of each price, what to
# multiply it by to get the price of the day (later splits and spin-offs). None: no price found.
OFFERS = [
    ("MCD", "CMG.B", "2006-10-05", 0.8879, None, None, 1, 1), ("WY", "UFS", "2007-03-06", 11.1442, "old", "old", 1, 1 / 6),
    ("HAL", "KBR", "2007-04-02", 1.5905, "old", "old", 1, 1), ("L", "LO", "2008-06-09", 0.70, None, None, 1, 1),
    ("KFT", "RAH", "2008-08-01", 0.6606, None, None, 1, 1), ("MET", "RGA.B", "2008-09-11", 1.2663, None, None, 1, 1),
    ("PG", "SJM", "2008-11-05", 1.6342, "old", "old", 1, 1), ("BMY", "MJN", "2009-12-17", 0.6313, "then", "then", 1, 1),
    ("PPG", "AXLL", "2013-01-25", 3.2562, "then", "then", 1, 1), ("PFE", "ZTS", "2013-06-21", 0.9898, "then", "then", 1, 1),
    ("WY", "TPH", "2014-07-02", 1.7003 * 1.297, "then", "then", 1, 1), ("CBS", "OUT", "2014-07-09", 2.1689, "then", "then", 1, 1),
    ("DHR", "NTCT", "2015-07-13", 2.4, "then", "then", 1, 1), ("DOW", "OLN", "2015-10-02", 2.9318 * 0.87482759, "then", "then", 1, 1),
    ("GE", "SYF", "2015-11-16", 1.0505, "then", "then", 1, 1), ("BAX", "BXLT", "2016-05-18", 1.1591, "then", "then", 1, 1),
    ("LMT", "LDOS", "2016-08-15", 8.2136, "then", "then", 1, 1), ("PG", "COTY", "2016-09-29", 3.9033, "then", "then", 1, 1),
    ("CBS", "ETM", "2017-11-16", 5.6796, "five", "old", 1, 1), ("FTV", "AIMC", "2018-09-25", 2.2117, "old", "old", 1.195, 1),
    ("LLY", "ELAN", "2019-03-08", 4.5121, "old", "old", 1, 1), ("DHR", "NVST", "2019-12-13", 5.5784, "old", "old", 1, 1),
    ("MCK", "CHNG", "2020-03-09", 11.4086, "old", "old", 1, 1), ("ECL", "CHX", "2020-06-02", 24.6667, "old", "old", 1, 1),
    ("DD", "IFF", "2021-01-29", 0.7180, "now", "now", 2.39 / 3, 1), ("MMM", "NEOG", "2022-08-31", 6.7713, "now", "now", 1.196, 1),
    ("JNJ", "KVUE", "2023-08-18", 8.0324, "now", 23.62, 1, 1), ("CMI", "ATMU", "2024-03-13", 12.0298, "now", "now", 1, 1),
    ("LEN", "MRP", "2025-11-21", 4.1367, "now", "now", 1, 1), ("MDT", "MMED", "2026-10-09", 4.5939, "now", "now", 1, 1)]
FUNDS = {"跟議員買賣": ["NANC", "GOP"], "跟對沖基金": ["GURU", "GVIP"], "網民情緒": ["BUZZ"], "AI 揀股": ["AIEQ"], "新股": ["IPO", "FPX"],
         "分拆股": ["CSD"], "回購股": ["PKW"], "追強勢股": ["MTUM", "SPMO", "PDP", "QMOM", "MMTM", "JMOM", "FDMO", "VFMO", "DWAS"],
         "板塊輪換": ["FV", "FVC", "FCTR", "DYNF"], "睇平均線入市離市": ["PTLC", "LFEQ"], "突破": ["BOUT", "FFTY"], "創新股": ["ARKK"]}


# ---------------------------------------------------------------- data
def fetch() -> None:
    import requests

    def get(url: str) -> bytes:
        r = requests.get(url, timeout=900)
        if r.status_code == 404:                         # a holiday
            return b""
        r.raise_for_status()
        return r.content

    keep = {f: {o[k] for o in OFFERS for k in (0, 1) if o[4 + k] == f} for f in ("old", "then", "five", "now")}
    tables: dict[tuple[str, str], pd.DataFrame] = {}
    z = zipfile.ZipFile(io.BytesIO(get(base.STOCKS)))
    days = pd.to_datetime(z.read("calendars/day.txt").decode().split())
    for n in keep["old"]:
        x = {}
        for f in ("open", "close", "factor"):
            b, x[f] = np.frombuffer(z.read(f"features/{n.lower()}/{f}.day.bin"), "<f4"), np.full(len(days), np.nan)
            x[f][int(b[0]):int(b[0]) + len(b) - 1] = b[1:]
        tables["old", n] = pd.DataFrame({k: x[k] / x["factor"] for k in ("open", "close")}, days).dropna()
    around = {f"{d:%Y/%Y%m%d}" for o in OFFERS if o[4] == "then" and o[2] > "2015-03"
              for d in pd.bdate_range(pd.Timestamp(o[2]) - pd.Timedelta(days=15), pd.Timestamp(o[2]) + pd.Timedelta(days=18))}
    rows = []
    for f in [f"2015/000{k}_initial" for k in (1, 2, 3)] + sorted(around):
        packed = get(DAILY + f + ".tar.gz")
        for m in tarfile.open(fileobj=io.BytesIO(packed)) if packed else []:
            if m.name.endswith("prices.csv") and m.size:
                d = pd.read_csv(tarfile.open(fileobj=io.BytesIO(packed)).extractfile(m), keep_default_na=False)
                rows.append(d[d.symbol.isin(keep["then"])])
    five = pd.read_csv(io.BytesIO(get(FIVE)), keep_default_na=False).rename(columns={"Name": "symbol"})
    for f, d in (("then", pd.concat(rows)), ("five", five[five.symbol.isin(keep["five"])])):
        for n, g in d.groupby("symbol"):
            g = g.assign(date=pd.to_datetime(g.date)).drop_duplicates("date", keep="last").set_index("date").sort_index()
            tables[f, n] = g[["open", "close"]].astype(float)
    now = pd.read_parquet(CACHE / "us_daily.parquet", columns=["ticker", "date", "open", "close"], filters=[("ticker", "in", sorted(keep["now"]))])
    for n, g in now.groupby("ticker"):
        tables["now", n] = g.assign(date=pd.to_datetime(g.date)).set_index("date").sort_index()[["open", "close"]].astype(float)
    pd.to_pickle(tables, CACHE / "offers.pkl")

    wheel = next(f["url"] for f in requests.get(REPORTS, timeout=60).json()["urls"] if f["filename"].endswith(".whl"))
    w = zipfile.ZipFile(io.BytesIO(get(wheel)))
    with tempfile.TemporaryDirectory() as t:
        file = Path(t) / "e.db"
        file.write_bytes(w.read(next(n for n in w.namelist() if re.search(r"\.(db|sqlite3?)$", n))))
        link = sqlite3.connect(file)
        d = pd.read_sql("select Ticker as ticker, Earnings_Date as date from earnings", link)
        link.close()
    d.assign(ticker=d.ticker.str.replace(".", "-"), date=pd.to_datetime(d.date)).to_pickle(CACHE / "reports.pkl")
    v = {k: pd.read_csv(io.BytesIO(get(VIXES.format(k))), index_col="date", parse_dates=True).close for k in ("VIX", "VIX3M")}
    pd.DataFrame(v).to_pickle(CACHE / "vix3m.pkl")
    print(len(tables), "price series;", len(d), "report dates;", len(v["VIX3M"]), "days of VIX3M")


def funds(names: list[str]) -> dict[str, pd.DataFrame]:
    """Open and close of funds of today, on the S&P 500 fund's days."""
    d = pd.read_parquet(CACHE / "us_daily.parquet", columns=["ticker", "date", "open", "close"], filters=[("ticker", "in", ["SPY", *names])])
    d["date"] = pd.to_datetime(d.date)
    days = pd.DatetimeIndex(sorted(d.date[d.ticker == "SPY"]))
    return {k: d.pivot(index="date", columns="ticker", values=k).reindex(days).astype(float) for k in ("open", "close")}


def grown(price: pd.Series) -> np.ndarray:
    """A price with the dividends of the S&P 500 fund on top."""
    return price.to_numpy() * (1 + earlier.DIVIDEND / 252) ** np.arange(len(price))


def between(days: pd.DatetimeIndex, span: tuple[str, str]) -> tuple[int, int]:
    return int(days.searchsorted(pd.Timestamp(span[0]))), int(days.searchsorted(pd.Timestamp(span[1]), "right")) - 1


def judge(run, others: dict[str, np.ndarray], years: float) -> dict:
    """`run(times)` gives the line at so many times the costs."""
    year, free = (lambda v: round(float(100 * v[-1] ** (1 / years) - 100), 1)), base.verdict(run(0), others, list(others), 5, years)
    return base.verdict(run(1), others, list(others), 5, years) | {"no_cost": free["year"], "no_cost_t": free["t"], "double_cost": year(run(2))}


# ---------------------------------------------------------------- Q: exchange offers
def deals(tables: dict, days: pd.DatetimeIndex, span: tuple[str, str], buy: int = BUY, sell: int = SELL, harsh: bool = False) -> list[dict]:
    """One row an offer: the session to buy at the open, the session to sell at the open, and what one parent share is worth at
    each open in between: its own price while it can be held, afterwards that of the shares received. `harsh`: an offer without
    a price loses a tenth, and so does one whose last price is not from the market itself."""
    got = []
    for parent, share, last, ratio, f, g, k, m in OFFERS:
        if not span[0] <= last <= span[1]:
            continue
        e = int(days.searchsorted(pd.Timestamp(last), "right")) - 1
        a, z, row = e - buy, e + sell, {"parent": parent, "share": share, "last": last, "ratio": ratio}
        if f is None:
            if harsh:
                got.append(row | {"a": a, "z": z, "price": None, "path": np.append(np.ones(z - a), 0.9)})
            continue
        p = tables[f, parent].open.reindex(days[a:e + 1]) * k
        if isinstance(g, float):
            q = np.full(z - e, g * (0.9 if harsh else 1))
        else:
            t = tables[g, share] * m
            q = t.open.reindex(days[e + 1:z + 1]).fillna(t.close.reindex(days).ffill()[days[e + 1:z + 1]]).to_numpy()
        path = np.concatenate([p.to_numpy(), ratio * q])
        assert np.isfinite(path).all(), (parent, share)
        got.append(row | {"a": a, "z": z, "price": path[0], "path": path / path[0]})
    return sorted(got, key=lambda d: d["a"])


def exchange(deal: list[dict], fund: np.ndarray, a: int, z: int, times: float = 1, fee: float = 0) -> tuple[np.ndarray, list[dict]]:
    """Value at every open of a pot that is in the S&P 500 fund, but takes part in every offer with whole shares, 99 at most."""
    money, held, line, made = float(POT), [], [1.0], []
    for i in range(a, z + 1):
        for d in [h for h in held if h["z"] == i]:
            got = d["put"] * d["path"][-1]
            net = got - charge(got, times) - fee
            made.append({k: d[k] for k in ("parent", "share", "last")} | {"put": round(d["put"]), "back": round(net), "gain": round(100 * (net / d["paid"] - 1), 2),
                                                                          "fund": round(100 * (fund[i] / fund[d["a"]] - 1), 2)})
            money += net - charge(net, times)
            held.remove(d)
        for d in [x for x in deal if x["a"] == i]:
            most = money / (1 + times * 0.02)            # room for the four costs
            n = ODD if d["price"] is None else min(ODD, int(most // d["price"]))
            put = most if d["price"] is None else n * d["price"]
            if n:
                paid = put + charge(put, times)
                money -= paid + charge(paid, times)
                held.append(d | {"put": put, "paid": paid})
        line.append((money + sum(h["put"] * h["path"][i - h["a"]] for h in held)) / POT)
        if i < z:
            money *= fund[i + 1] / fund[i]
    return np.array(line[1:]) / line[1], made


def t_of_trades(ahead: np.ndarray) -> float:
    """t of the average trade, turned into the value that is as rare under the normal curve: few trades give wide tails."""
    n = len(ahead)
    return float(stats.norm.ppf(stats.t.cdf(ahead.mean() / ahead.std(ddof=1) * np.sqrt(n), n - 1)))


def rule_q(span: tuple[str, str]) -> dict:
    f, tables = funds([]), pd.read_pickle(CACHE / "offers.pkl")
    days, fund = f["open"].index, grown(f["open"]["SPY"])
    a, z = between(days, span)
    others, years = {"S&P 500": fund[a:z + 1] / fund[a]}, (days[z] - days[a]).days / 365.25
    deal = deals(tables, days, span)
    line, made = exchange(deal, fund, a, z)
    beyond = lambda made: np.array([m["gain"] - m["fund"] for m in made])
    ahead, (worse, made2) = beyond(made), exchange(deals(tables, days, span, harsh=True), fund, a, z)
    harsh = base.verdict(worse, others, ["S&P 500"], 5, years) | {"t_trades": round(t_of_trades(beyond(made2)), 2), "trades": len(made2)}
    other = {}
    for b in (3, 5, 8):
        for s in (6, 8, 10):
            m = exchange(deals(tables, days, span, b, s), fund, a, z)[1]
            other[f"-{b}/+{s}"] = [round(float(beyond(m).mean()), 2), round(t_of_trades(beyond(m)), 2)]
    return judge(lambda t: exchange(deal, fund, a, z, t)[0], others, years) | {
        "trades": len(made), "won": round(100 * float(np.mean(ahead > 0))), "a_trade": round(float(ahead.mean()), 2),
        "t_trades": round(t_of_trades(ahead), 2), "harsh": {k: harsh[k] for k in ("year", "t_trades", "money", "trades")},
        "fee_40": base.verdict(exchange(deal, fund, a, z, 1, 40)[0], others, ["S&P 500"], 5, years)["year"], "other_days": other, "each": made}


# ---------------------------------------------------------------- T, R: the end of the month
def month_ends(days: pd.DatetimeIndex, n: int = 3) -> list[tuple[int, int, int]]:
    """For every month that is over: last session of the month before, the evening to change over, last session."""
    last = np.flatnonzero(days.month[1:] != days.month[:-1])
    return [(int(b), int(e) - n, int(e)) for b, e in zip(last[:-1], last[1:])]


def month_end(price: pd.DataFrame, bond: str, span: tuple[str, str], times: float = 1, only: str | None = None) -> tuple[np.ndarray, int]:
    """Value at every close of a pot in the S&P 500 fund that is in `bond` over the last three sessions of the month; `only`:
    in months in which the S&P 500 is ahead of that fund until then."""
    days, fund, b = price.index, grown(price["SPY"]), price[bond].to_numpy()
    a, z = between(days, span)
    away, spy = np.zeros(len(days), bool), price["SPY"].to_numpy()
    for before, i, e in month_ends(days):
        if a <= i and e <= z and (only is None or spy[i] / spy[before] > price[only].iat[i] / price[only].iat[before]):
            away[i:e] = True                             # from this close to the next
    pot, line, moves = float(POT), [1.0], 0
    for i in range(a, z):
        if away[i] != (i > a and away[i - 1]):
            pot -= 2 * charge(pot, times)
            moves += 1
        pot *= (b if away[i] else fund)[i + 1] / (b if away[i] else fund)[i]
        line.append(pot / POT)
    if away[z - 1]:
        pot -= 2 * charge(pot, times)
        line[-1] = pot / POT
    return np.array(line), int(np.ceil(moves / 2))


def rule_t(key: str, span: tuple[str, str]) -> dict:
    bond, only = ("TMF" if key == "T2" else "TLT"), ("TLT" if key == "R" else None)
    price = funds(["TLT", "TMF"])["close"]
    a, z = between(price.index, span)
    fund, b, years = grown(price["SPY"]), price[bond].to_numpy(), (price.index[z] - price.index[a]).days / 365.25
    ends = [(i, e) for _, i, e in month_ends(price.index) if a <= i and e <= z]
    x = np.array([[b[e] / b[i] - 1, fund[e] / fund[i] - 1] for i, e in ends]) * 100
    line = lambda t: month_end(price, bond, span, t, only)[0]
    return judge(line, {"S&P 500": fund[a:z + 1] / fund[a], "bond": b[a:z + 1] / b[a]}, years) | {
        "trades": month_end(price, bond, span, 1, only)[1], "months": len(ends), "bond_three_days": round(float(x[:, 0].mean()), 2),
        "fund_three_days": round(float(x[:, 1].mean()), 2)}


# ---------------------------------------------------------------- E: losers just before their report
def report_days(t: us.Table, dates: pd.DataFrame) -> dict[int, list[int]]:
    """Session of the report by column; a report on a closed day belongs to the next session."""
    by = {n: g.date.to_numpy() for n, g in dates.groupby("ticker")}
    got = {}
    for k, n in enumerate(t.x["close"].columns):
        d = by.get(us.RENAMED.get(n, n))
        if d is not None:
            i = t.days.searchsorted(d)
            got[k] = sorted({int(q) for q, x in zip(i, d) if q < len(t.days) and x >= t.days[0].to_datetime64()})
    return got


def before_report(t: us.Table, dates: pd.DataFrame, span: tuple[str, str], times: float = 1, start: float = POT) -> tuple[np.ndarray, list[float]]:
    """Value at every close, starting at 1 the evening before. Known at the close two sessions before the report: the stock's
    return over four sessions is in the lowest tenth of the index's members. Bought at the next open, the weakest first, a fifth
    of the pot each; sold at the open two sessions after the report."""
    o, c, can = t.x["open"].to_numpy(), t.x["close"].to_numpy(), t.can.to_numpy()
    a, z = between(t.days, span)
    weak = (t.x["close"] / t.x["close"].shift(4) - 1).where(t.can)
    place, weak = weak.rank(axis=1, pct=True).to_numpy(), weak.to_numpy()
    due: dict[int, list[tuple[float, int, int]]] = {}
    for k, reports in report_days(t, dates).items():
        for r in reports:
            if a <= r - 1 <= z and r >= 6 and can[r - 2, k] and place[r - 2, k] <= 0.1:
                due.setdefault(r - 1, []).append((weak[r - 2, k], k, r + 2))
    last = len(c) - 1 - np.isfinite(c[::-1]).argmax(0)
    cash, held, value, made = float(start), {}, [float(start)], []
    for i in range(a, z + 1):
        for k in [k for k, p in held.items() if i >= p["out"] or i > last[k]]:
            p = held.pop(k)
            money = p["n"] * (c[last[k], k] if i > last[k] else o[i, k])
            cash += money - charge(money, times)
            made.append((money - charge(money, times)) / p["paid"] - 1)
        for _, k, out in sorted(due.get(i, [])):
            if len(held) == SLOTS:
                break
            money = min(value[-1] / SLOTS, cash / (1 + times * (0.01 + us.DRAG)))
            if k in held or i > last[k] or money < value[-1] / SLOTS / 10:
                continue
            held[k] = {"n": money / o[i, k], "paid": money + charge(money, times), "out": out}
            cash -= held[k]["paid"]
        worth = sum(p["n"] * c[min(i, last[k]), k] for k, p in held.items())
        cash += worth * earlier.DIVIDEND / 252
        value.append(cash + worth)
    return np.array(value) / start, made


def older(names: set[str] | None = None) -> us.Table:
    p, can, index = base.stocks()
    if names is not None:
        can = can.loc[:, [us.RENAMED.get(n, n) in names for n in can.columns]]
        p = {k: v[can.columns] for k, v in p.items()}
    return us.Table(can.index, p, can, index["close"])


def halves(span: tuple[str, str]) -> list[tuple[bool, tuple[str, str]]]:
    """The span, cut where the older file of stocks ends: (from the newer file, span)."""
    got = []
    if span[0] <= SEAM[0]:
        got.append((False, (span[0], min(span[1], SEAM[0]))))
    if span[1] >= SEAM[1]:
        got.append((True, (max(span[0], SEAM[1]), span[1])))
    return got


def chain(parts: list[np.ndarray]) -> np.ndarray:
    line = parts[0]
    for p in parts[1:]:
        line = np.append(line, line[-1] * p[1:] / p[0])
    return line


def rule_e(span: tuple[str, str]) -> dict:
    dates = pd.read_pickle(CACHE / "reports.pkl")
    names, tables = set(dates.ticker), []
    for new, s in halves(span):
        t = us.stocks(us.load()) if new else older(names)
        if new:
            keep = [n in names for n in t.can.columns]
            t = us.Table(t.days, {k: v.loc[:, keep] for k, v in t.x.items()}, t.can.loc[:, keep], t.spy)
        tables.append((t, s))
    rival = [us.rivals(t, s) for t, s in tables]
    others, made = {k: chain([r[0][k] for r in rival]) for k in rival[0][0]}, []

    def line(times: float) -> np.ndarray:
        parts, money = [], float(POT)
        for t, s in tables:
            v, m = before_report(t, dates, s, times, money)
            parts.append(v)
            money *= v[-1]
            if times == 1:
                made.extend(m)
        return chain(parts)
    r = judge(line, others, sum(x[1] for x in rival))
    return r | us.trades(made)


# ---------------------------------------------------------------- V: selling volatility while it is calm
def calm(vix: pd.DataFrame, days: pd.DatetimeIndex) -> np.ndarray:
    v = vix.dropna().reindex(days, method="ffill")
    return (v["VIX"] < v["VIX3M"]).to_numpy()


def switch(price: np.ndarray, on: np.ndarray, a: int, z: int, times: float = 1) -> tuple[np.ndarray, int]:
    """Value at every open of a pot that holds one fund after an evening on which `on` is true, cash after the others."""
    pot, line, moves, held = float(POT), [1.0], 0, False
    for i in range(a, z):
        if on[i - 1] != held:
            pot -= charge(pot, times)
            held, moves = on[i - 1], moves + 1
        if held:
            pot *= price[i + 1] / price[i]
        line.append(pot / POT)
    return np.array(line), moves


def rule_v(span: tuple[str, str]) -> dict:
    f = funds(["SVXY"])
    days, fund, svxy = f["open"].index, grown(f["open"]["SPY"]), f["open"]["SVXY"].to_numpy()
    a, z = between(days, span)
    on = calm(pd.read_pickle(CACHE / "vix3m.pkl"), days)
    line = lambda t: switch(svxy, on, a, z, t)[0]
    r = judge(line, {"S&P 500": fund[a:z + 1] / fund[a], "SVXY": svxy[a:z + 1] / svxy[a]}, (days[z] - days[a]).days / 365.25)
    return r | {"trades": switch(svxy, on, a, z)[1], "share_of_days": round(100 * float(on[a - 1:z].mean()))}


# ---------------------------------------------------------------- J: the year's worst, over January
def january(t: us.Table, span: tuple[str, str], times: float = 1, start: float = POT) -> tuple[np.ndarray, list[dict]]:
    """Value at every open of a pot in the S&P 500 fund that from the open of the year's last session to the first open of
    February holds the five members that lost most since the last close of the year before, as seen the evening before."""
    c, days = t.x["close"], t.days
    o = t.x["open"].fillna(c.ffill()).to_numpy()         # a share that vanished counts at its last close
    fund, (a, z) = grown(t.spy), between(days, span)
    ends = np.flatnonzero(days.year[1:] != days.year[:-1])
    plan = {}
    for before, e in zip(ends[:-1], ends[1:]):
        after = np.flatnonzero((days.year == days.year[e] + 1) & (days.month == 2))
        out = int(after[0]) if len(after) else z + 1
        if a <= e and out <= z:
            lost = (c.iloc[e - 1] / c.iloc[before] - 1).where(t.can.iloc[e - 1]).dropna().sort_values(kind="stable")
            if len(lost) >= SLOTS:
                plan[int(e)] = (out, [t.can.columns.get_loc(n) for n in lost.index[:SLOTS]])
    pot, line, held, made = float(start), [1.0], None, []
    for i in range(a, z + 1):
        if held and held["out"] == i:
            money = held["n"] * o[i, held["k"]]
            back = sum(m - charge(m, times) for m in money)
            made.append({"year": int(days.year[i]), "names": [t.can.columns[k] for k in held["k"]], "gain": round(100 * (back / held["pot"] - 1), 1),
                         "fund": round(100 * (fund[i] / fund[held["i"]] - 1), 1)})
            pot, held = back - charge(back, times), None
        if i in plan:
            out, k = plan[i]
            pot -= charge(pot, times)
            each = pot / SLOTS
            held = {"n": np.array([(each - charge(each, times)) / o[i, x] for x in k]), "k": k, "out": out, "pot": pot, "i": i}
        if i > a:
            line.append((float(held["n"] @ o[i, held["k"]]) if held else pot) / start)
        if i < z and not held:
            pot *= fund[i + 1] / fund[i]
    return np.array(line), made


def rule_j(span: tuple[str, str]) -> dict:
    spy, tables = funds([])["open"]["SPY"], []
    for new, s in halves(span):
        t = us.stocks(us.load()) if new else older()
        tables.append((us.Table(t.days, t.x, t.can, spy.reindex(t.days)), s))
    ends = [between(t.days, s) for t, s in tables]
    others = {"S&P 500": chain([grown(t.spy)[a:z + 1] / grown(t.spy)[a] for (t, _), (a, z) in zip(tables, ends)]), "all stocks": chain(
        [base.average(t.can.to_numpy()[a - 1:z - 1], (t.x["open"].shift(-1) / t.x["open"] + earlier.DIVIDEND / 252).to_numpy()[a:z], 5) for (t, _), (a, z) in zip(tables, ends)])}
    years, made = sum((t.days[z] - t.days[a]).days for (t, _), (a, z) in zip(tables, ends)) / 365.25, []

    def line(times: float) -> np.ndarray:
        parts, money = [], float(POT)
        for t, s in tables:
            v, m = january(t, s, times, money)
            parts.append(v)
            money *= v[-1]
            if times == 1:
                made.extend(m)
        return chain(parts)
    r = judge(line, others, years)
    ahead = np.array([m["gain"] - m["fund"] for m in made])
    return r | {"trades": len(made), "won": round(100 * float(np.mean(ahead > 0))), "a_trade": round(float(ahead.mean()), 2), "each": made}


# ---------------------------------------------------------------- O: only overnight
def overnight(o: np.ndarray, c: np.ndarray, a: int, z: int, times: float = 1) -> np.ndarray:
    """Value at every close, before the next purchase at that close."""
    pot, line = float(POT), [1.0]
    for i in range(a, z):
        pot -= charge(pot, times)
        pot *= o[i + 1] / c[i]
        pot -= charge(pot, times)
        line.append(pot / POT)
    return np.array(line)


def rule_o(span: tuple[str, str]) -> dict:
    f = funds(["TQQQ"])
    days, fund, o, c = f["close"].index, grown(f["close"]["SPY"]), f["open"]["TQQQ"].to_numpy(), f["close"]["TQQQ"].to_numpy()
    a, z = between(days, span)
    return judge(lambda t: overnight(o, c, a, z, t), {"S&P 500": fund[a:z + 1] / fund[a], "TQQQ": c[a:z + 1] / c[a]}, (days[z] - days[a]).days / 365.25) | {"trades": z - a}


# ---------------------------------------------------------------- real funds
def real_funds() -> dict:
    """Price without dividends against the S&P 500 fund's without dividends, over each half of every fund's record."""
    price, got = funds([n for f in FUNDS.values() for n in f])["close"], {}
    for kind, names in FUNDS.items():
        for n in names:
            p = price[n].dropna()
            s, half, r = price["SPY"][p.index], len(p) // 2, {"kind": kind, "since": str(p.index[0].date())}
            for k, (i, j) in {"first": (0, half), "second": (half, len(p) - 1), "all": (0, len(p) - 1)}.items():
                y = 365.25 / (p.index[j] - p.index[i]).days
                r[k] = [round(float(100 * (v.iloc[j] / v.iloc[i]) ** y - 100), 1) for v in (p, s)]
            r["worst"] = [round(float(100 * (v / v.cummax() - 1).min())) for v in (p, s)]
            got[n] = r
    return got


# ---------------------------------------------------------------- run
RULES = {"Q": rule_q, "T1": lambda s: rule_t("T1", s), "T2": lambda s: rule_t("T2", s), "R": lambda s: rule_t("R", s), "E": rule_e, "V": rule_v, "J": rule_j, "O": rule_o}


def run(phase: str) -> dict:
    n = ("first", "second").index(phase)
    done = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    if phase == "second":
        assert "second" not in done, "the second period is opened once"
    sits = [k for k, r in done["first"].items() if r["sits"]] if n else list(RULES)
    got = {k: RULES[k](PERIOD[k][n]) for k in sits}
    for k, r in got.items():                             # Q trades once a year: its trades are judged, not its weeks
        r["pass" if n else "sits"] = bool(r["t_trades" if k == "Q" else "t"] >= (PASS if n else GATE) and r["money"])
    done[phase] = got
    if n == 0:
        done["funds"] = real_funds()
    OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return got


if __name__ == "__main__":
    if sys.argv[1] == "fetch":
        fetch()
    else:
        for key, r in run(sys.argv[1]).items():
            print(f"{key:3s}{NAMES[key]:20s}", {k: v for k, v in r.items() if k != "each"})
