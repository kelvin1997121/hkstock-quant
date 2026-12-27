"""Runs research/PREREG_2026-12-28b_hk_training.md exactly: the program of train_system.py with Hong Kong's prices,
costs and periods in place of the American ones. Do not change definitions here without a new pre-registration.

  python -m research.test_short_strategies fetch    # S&P 500 and VIX, if not there yet
  python -m research.train_hk fetch                 # Hong Kong stocks, 12 MB
  python -m research.train_hk dev                   # train and choose
  python -m research.train_hk locked                # the one exam, chosen settings only
"""
from __future__ import annotations

import io
import sys
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

from hkstock import indicators, levels, paper, scoring
from hkstock.data import Prices
from research import train_system as base

OUT = Path(__file__).parent / "results_2026-12-28b.json"
SET = "https://raw.githubusercontent.com/Softpandaa/hsi-path-embeddings/ecbf09e2218bc6d8f2d8a5b99c635c4ee24f7a4d/data/"
PERIOD = {"stock": {"dev": ("2009-07-02", "2017-12-29"), "locked": ("2018-01-02", "2026-08-31")},
          "rank": {"dev": ("2010-01-04", "2017-12-29"), "locked": ("2018-01-02", "2026-08-31")}}
FAULTS = {"0004.HK": "2017-11-16"}                       # a spin-off the set counts as a rise
SPIKES = {("0700.HK", "2009-07-07"): "low", ("0386.HK", "2010-07-02"): "high", ("2388.HK", "2010-10-15"): "high"}
DIVIDEND, TAX = 0.034, 0.002                             # what the index pays a year; tax on the dividends of mainland companies
POT, ORDER = 34_000, 20_000                              # HK$: the pot of B and D; one trade of A
FEE, SLIP = paper.fee("hk", "buy", 1, ORDER) / ORDER, 0.001
ENOUGH = 30                                              # stocks with a score, for a day to have candidates
HELD = (10, 20, 60)


# ---------------------------------------------------------------- data
def clean(rows: pd.DataFrame, lists: pd.DataFrame, index: pd.DataFrame) -> dict:
    """Day by stock tables, adjusted for dividends too, and the repairs the registration names."""
    p = {k: rows.pivot(index="date", columns="ticker", values=k) for k in ("open", "high", "low", "close", "adj_close", "volume")}
    p = {k: v.loc[v.index.isin(index.index)] for k, v in p.items()}       # typhoon days are no trading days
    o, h, l, c, v = (p[k].copy() for k in ("open", "high", "low", "close", "volume"))
    days, before = c.index, c.shift()
    still = (v == 0) & (c == before) & (h == l)          # nothing happened: suspended, unless the whole market has no volume
    blank = (v > 0).sum(axis=1) < 0.5 * c.notna().sum(axis=1)
    traded = c.notna() & ~still.where(~blank, False).astype(bool)
    v = v.where(v > 0, v.where(v > 0).rolling(20, min_periods=1).median().shift()).where(traded, 0.0)
    for (n, d), side in SPIKES.items():
        (l if side == "low" else h).loc[d, n] = (np.fmin if side == "low" else np.fmax)(o.loc[d, n], c.loc[d, n])
    ends = (o, h, l, c)
    h, l = (f.reduce([x.to_numpy() for x in ends]) for f in (np.fmax, np.fmin))
    factor = (p["adj_close"] / c).where(p["adj_close"] > 0)
    member = pd.DataFrame(False, days, c.columns)
    for r in lists.itertuples():
        if r.ticker in member:
            member.loc[(days >= r.in_date) & ~(days >= r.out_date), r.ticker] = True       # no date: still in
    return {"open": o * factor, "high": h * factor, "low": l * factor, "close": c * factor, "volume": v / factor,
            "traded": traded, "member": member & factor.notna(), "index": index.loc[days, ["open", "close"]]}


def fetch() -> None:
    import requests

    def table(name: str, dates: list[str]) -> pd.DataFrame:
        r = requests.get(SET + name, timeout=300)
        r.raise_for_status()
        return pd.read_csv(io.BytesIO(r.content), parse_dates=dates, compression="gzip" if name.endswith("gz") else None)
    t = clean(table("stocks.csv.gz", ["date"]), table("hsi_membership.csv", ["in_date", "out_date"]), table("hsi.csv", ["date"]).set_index("date"))
    base.CACHE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(base.CACHE / "hk.npz", days=t["close"].index.strftime("%Y-%m-%d").to_numpy(str), names=t["close"].columns.to_numpy(str),
                        **{k: v.to_numpy() for k, v in t.items()})
    print(len(t["close"]), "days", t["close"].shape[1], "stocks", int(t["member"].iloc[-1].sum()), "members on the last day")


def stocks() -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    """Day by stock tables (`traded`: not suspended); which stocks one could pick that day (in the Hang Seng Index, a year
    of prices, traded, no wrong price in the year before or the three weeks after); the index's open and close."""
    z = np.load(base.CACHE / "hk.npz")
    days, names = pd.to_datetime(z["days"]), z["names"]
    p = {k: pd.DataFrame(z[k], days, names) for k in ("open", "high", "low", "close", "volume", "traded")}
    can = pd.DataFrame(z["member"], days, names) & (p["close"].notna().rolling(250).sum() == 250) & p["traded"] & (p["volume"] > 0)
    for n, d in FAULTS.items():
        i = days.get_loc(d)
        can.iloc[max(i - 15, 0):i + 251, can.columns.get_loc(n)] = False
    return p, can, pd.DataFrame(z["index"], days, ["open", "close"])


# ---------------------------------------------------------------- A: how a candidate is bought and sold
def candidates(p: dict, can: pd.DataFrame) -> dict[str, np.ndarray]:
    """The ten best short scores of every day with the system's own levels, as in train_system.py."""
    prices = Prices(p["close"], p["high"], p["low"], p["volume"])
    f = indicators.features(prices)
    lv = levels.frames(prices, f)
    score = scoring.short_score({k: v.where(can) for k, v in f.items()}, list(can.columns))
    s = score.where(can & lv["stop"].notna() & lv["t1"].notna()).to_numpy()
    order = np.argsort(np.where(np.isfinite(s), -s, np.inf), axis=1, kind="stable")[:, :base.FIRST]
    day = np.flatnonzero(np.isfinite(s).sum(1) >= ENOUGH)
    row, col = np.repeat(day, base.FIRST), order[day].ravel()
    at = lambda frame: frame.to_numpy()[row, col]
    return {"day": row, "col": col, "eh": at(lv["entry_high"]), "st": at(lv["stop"]), "t1": at(lv["t1"]), "atr": at(lv["atr"]),
            "ref": at(p["close"])}


def trade(p: dict, index: pd.DataFrame, k: dict, ways, span: tuple[str, str], fee: float = FEE, slip: float = SLIP) -> dict:
    """As in train_system.py. A day on which a stock is suspended does not count for its order or its ten sessions."""
    days = p["close"].index
    o, h, l, c = (p[x].to_numpy(np.float64) for x in ("open", "high", "low", "close"))
    o = np.where(p["traded"], o, np.nan)
    a, z = days.searchsorted(pd.Timestamp(span[0])), days.searchsorted(pd.Timestamp(span[1]), "right") - 1
    use = (k["day"] >= a) & (k["day"] <= z - base.VALID - base.HOLD)
    args = [k[x][use] for x in ("day", "col", "eh", "st", "t1", "atr", "ref")]
    out = {}
    for w in ways:
        (e, em), (s, sm), (g, gm) = base.ENTRY[w[0]], base.STOP[w[1]], base.GOAL[w[2]]
        net, idx, held, busy = base.follow(o, h, l, c, index["open"].to_numpy(np.float64), index["close"].to_numpy(np.float64), *args,
                                           base.KIND[e], em, base.KIND[s], sm, base.KIND[g], gm, fee, slip)
        out[w] = tuple(x.reshape(-1, base.FIRST) for x in (net - held * TAX / 252, idx + busy * DIVIDEND / 252, held))
    return out


# ---------------------------------------------------------------- B and D: pots
def cost(kind: str, n: int) -> float:
    """One side, for one of n equal parts of the pot: Futu's charges, stamp duty included, and 0.1% slippage."""
    return paper.fee("hk", "buy", 1, POT / n) / (POT / n) + SLIP


class Book(base.Book):
    """As in train_system.py. A suspended stock can be neither picked nor bought; one held keeps its last price."""

    def __init__(self, kind: str, span: tuple[str, str]):
        self.kind, m = kind, base.market()
        self.p, can, self.index = stocks()
        self.can = can & self.p["traded"].shift(-1, fill_value=True)
        o, c = self.p["open"], self.p["close"]
        self.open, self.close, self.usd, self.lead, self.days = o, c, c * self.p["volume"], self.index["close"], c.index
        late = m["vix"].set_axis(m.index + pd.Timedelta(days=1))          # New York closes after Hong Kong
        self.vix = late.reindex(late.index.union(c.index)).ffill().reindex(c.index)
        self.a, self.z = c.index.searchsorted(pd.Timestamp(span[0])), c.index.searchsorted(pd.Timestamp(span[1]), "right") - 1
        self.before, self.now = slice(self.a - 1, self.z), slice(self.a, self.z + 1)
        grow = lambda first, last: (first.shift(-1) / first).fillna(last / first)
        self.grow = (grow(o, c) - TAX / 252).to_numpy()[self.now]
        self.years = (self.days[self.z] - self.days[self.a]).days / 365.25
        path = lambda g: np.cumprod(np.append(1.0, g))
        fund = m["fund"].reindex(c.index.union(m.index)).ffill().reindex(c.index).pct_change().to_numpy()[self.now]
        self.others = {"S&P 500": path(1 + fund), "Hang Seng Index": path((grow(self.index["open"], self.index["close"]) + DIVIDEND / 252).to_numpy()[self.now]),
                       "all stocks": base.average(self.can.to_numpy()[self.before], self.grow, base.STEP[kind])}


# ---------------------------------------------------------------- run
for name, value in {"stocks": stocks, "candidates": candidates, "trade": trade, "cost": cost, "Book": Book, "PERIOD": PERIOD, "FEE": FEE, "SLIP": SLIP,
                    "LEARNERS": list(product(("lines", "trees"), (0, 1), HELD, (5, 10))), "HELD": {"stock": HELD},
                    "MARKETS": {"stock": ["Hang Seng Index", "all stocks"]},
                    "NAMES": {"A": "點樣買賣港股候選", "B": "學習排名揀港股", "D": "自動搜尋港股規則"}}.items():
    assert hasattr(base, name)
    setattr(base, name, value)                           # everything else is the program as it was tested

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fetch":
        fetch()
    elif cmd in ("dev", "locked"):
        base.run(cmd, *(sys.argv[2:3] or ["ABD"]), out=OUT)
    else:
        raise SystemExit(__doc__)
