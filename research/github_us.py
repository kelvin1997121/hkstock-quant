"""Runs the US half (F, M, W) and the two coin averages (B) of research/PREREG_2026-12-28d_github.md exactly. Do not change
definitions here without a new pre-registration.

  python -m research.test_short_strategies fetch    # the S&P 500 and daily coin prices, if not there yet
  python -m research.github_us fetch                # all US shares and funds, 480 MB (needs pyarrow)
  python -m research.github_us first                # the first period
  python -m research.github_us second               # once: the later period of those that passed the first
"""
from __future__ import annotations

import io
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from research import test_short_strategies as earlier
from research import train_system as base

CACHE, OUT = base.CACHE, Path(__file__).parent / "results_2026-12-28d.json"
RELEASE = "https://github.com/debbyu-gif/tos-market-data/releases/download/data/"
SPELLS = "https://raw.githubusercontent.com/fja05680/sp500/6dbde3d/S%26P%20500%20Ticker%20Intervals.csv"
START = "2019-06-03"                                     # a year and a half before the first signal
RENAMED = {"ABC": "COR", "ANTM": "ELV", "BK": "BNY", "BLL": "BALL", "EQR": "VMRK", "FB": "META", "FBHS": "FBIN", "FI": "FISV",
           "FLT": "CPAY", "GPS": "GAP", "HFC": "DINO", "LB": "BBWI", "MMC": "MRSH", "NLOK": "GEN", "PEAK": "DOC", "PKI": "RVTY",
           "RE": "EG", "SATS": "ECHO", "WLTW": "WTW"}    # members whose prices the file keeps under their name of today
FUNDS = ["SPY", "QQQ", "TQQQ", "SPXL", "UPRO", "TECL", "UVXY", "SQQQ", "TLT"]
PERIOD = {"F": (("2023-01-03", "2024-12-31"), ("2025-01-02", "2026-12-24")),
          "M": (("2021-01-04", "2023-12-29"), ("2024-01-02", "2026-12-24")),
          "W": (("2021-01-04", "2023-12-29"), ("2024-01-02", "2026-12-24")),
          "B": (("2021-04-01", "2023-12-31"), ("2024-01-01", "2026-11-30"))}
POT, SLOTS, RISK, DRAG = 4350, 5, 0.01, 0.0005           # US$; places; share of the pot lost at the stop; slippage of one order
NASDAQ = 0.004                                           # dividends of the Nasdaq-100 fund a year after tax
GATE, PASS = base.GATE, base.PASS
NAMES = {"F": "TQQQ For The Long Term", "M": "Stocks on the Move", "B1": "比特幣高過 50 日線先揸", "B2": "以太幣高過 50 日線先揸",
         "W03": "9/21 日線交叉", "W04": "升勢中 RSI 回落", "W11": "Qullamaggie 突破", "W12": "3/6/12 個月都強", "W13": "四條均線順排",
         "W14": "ADX 趨勢", "W16": "Minervini 模板首日", "W17": "成交量趨勢", "W18": "加速突破", "W19": "海龜 20 日突破",
         "W21": "一年高位附近回調", "W22": "RSI(2) 撈底", "W23": "最強股回調"}
RARE = {"W04", "W11"}                                    # as written they give 0 and 11 signals in three years: nothing to judge


# ---------------------------------------------------------------- data
def fetch() -> None:
    import pyarrow.parquet as pq
    import requests
    file = CACHE / "us_daily.parquet"
    if not file.exists():
        with requests.get(RELEASE + "daily.parquet", stream=True, timeout=900) as r, open(file.with_suffix(".part"), "wb") as f:
            r.raise_for_status()
            for part in r.iter_content(1 << 20):
                f.write(part)
        file.with_suffix(".part").rename(file)
    d = pq.read_table(file, filters=[("date", ">=", pd.Timestamp(START).date())]).to_pandas()
    listed = pd.read_csv(io.BytesIO(requests.get(RELEASE + "tickers.csv", timeout=60).content), keep_default_na=False)
    spells = pd.read_csv(SPELLS, keep_default_na=False)
    d["date"] = pd.to_datetime(d.date)
    d["usd"] = d.close * d.volume
    big = d.groupby(["ticker", d.date.dt.year]).usd.median()
    names = sorted(set(big[big >= 1e6].index.get_level_values(0)) | set(FUNDS))
    d = d[d.ticker.isin(names)]
    days = np.sort(d.date.unique())
    i, k = np.searchsorted(days, d.date.to_numpy()), np.searchsorted(names, d.ticker.to_numpy())
    table = {}
    for f in ("open", "high", "low", "close", "volume"):
        table[f] = np.full((len(days), len(names)), np.nan, np.float32)
        table[f][i, k] = d[f].to_numpy()
    place, member = {n: q for q, n in enumerate(names)}, np.zeros((len(days), len(names)), bool)
    for s in spells.itertuples():
        n = s.ticker.replace(".", "-")
        n = RENAMED.get(n, n)
        if n in place:
            a, z = np.searchsorted(days, np.datetime64(s.start_date)), np.searchsorted(days, np.datetime64(s.end_date or "2100-01-01"))
            member[a:z, place[n]] = True
    fund = set(listed.ticker[listed.etf.astype(str).str.lower().isin(("true", "y", "yes", "1"))]) | set(FUNDS)
    np.savez(CACHE / "us_new.npz", days=days.astype("datetime64[D]").astype(str), names=np.array(names), member=member,
             fund=np.array([n in fund for n in names]), **table)
    print(len(days), "days", len(names), "tickers", sum(n in fund for n in names), "funds;", int(member[-1].sum()), "members on the last day")


def load() -> dict:
    z = np.load(CACHE / "us_new.npz")
    return {k: z[k] for k in z.files} | {"days": pd.to_datetime(z["days"])}


def one(d: dict, name: str, what: str = "close") -> pd.Series:
    return pd.Series(d[what][:, list(d["names"]).index(name)].astype(float), d["days"])


@dataclass
class Table:
    """What M and W need, day by stock."""
    days: pd.DatetimeIndex
    x: dict[str, pd.DataFrame]                           # open, high, low, close, volume
    can: pd.DataFrame                                    # stocks one could pick at that day's close
    spy: pd.Series
    more: dict = field(default_factory=dict)

    def __post_init__(self):
        later = self.x["close"].bfill().notna()          # a day without trading in the middle keeps the last price
        c = self.x["close"].ffill(limit=5).where(later)
        self.x = {k: v.where(self.x["close"].notna(), 0.0 if k == "volume" else c).where(c.notna()) for k, v in self.x.items()}
        self.can = self.can & (c.notna().rolling(253).sum() == 253)
        self.up = self.spy > self.spy.rolling(200).mean()


def stocks(d: dict, wide: bool = False) -> Table:
    """The S&P 500 as it was that day; `wide`: the 2,000 most traded shares, without those that have since disappeared."""
    days, frame = d["days"], lambda k, use: pd.DataFrame(d[k][:, use].astype(float), d["days"], d["names"][use])
    if wide:
        use = ~d["fund"]
        usd = (frame("close", use) * frame("volume", use)).rolling(60).median()
        can = usd.rank(axis=1, ascending=False) <= 2000
        can = can.loc[:, can.loc["2020-12":].any()]
        use = np.isin(d["names"], can.columns)
    else:
        use = d["member"].any(0)
        can = pd.DataFrame(d["member"][:, use], days, d["names"][use])
    return Table(days, {k: frame(k, use) for k in ("open", "high", "low", "close", "volume")}, can, one(d, "SPY"))


# ---------------------------------------------------------------- measures
def wilder(x, n: int):
    return x.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def rsi(c, n: int):
    d = c.diff()
    up, down = wilder(d.clip(lower=0), n), wilder(-d.clip(upper=0), n)
    return 100 * up / (up + down)


def true_range(x: dict) -> pd.DataFrame:
    last = x["close"].shift()
    return pd.DataFrame(np.maximum(np.maximum(x["high"], last), 0) - np.minimum(x["low"], last))


def measures(t: Table) -> dict[str, pd.DataFrame]:
    o, h, l, c, v = (t.x[k] for k in ("open", "high", "low", "close", "volume"))
    ema = lambda n: c.ewm(span=n, adjust=False, min_periods=n).mean()
    sma, ret = (lambda y, n: y.rolling(n).mean()), (lambda n: c / c.shift(n) - 1)
    tr, up, down = true_range(t.x), h.diff(), -l.diff()
    atr = wilder(tr, 14)
    plus, minus = (100 * wilder(a.where((a > b) & (a > 0), 0.0).where(tr.notna()), 14) / atr for a, b in ((up, down), (down, up)))
    typical = (h + l + c) / 3
    strength = 0.4 * ret(63) + 0.2 * (ret(126) + ret(189) + ret(252))
    m = {f"e{n}": ema(n) for n in (9, 10, 20, 21)} | {f"s{n}": sma(c, n) for n in (50, 150, 200)} | {f"r{n}": ret(n) for n in (21, 63, 126, 252)}
    return m | {"atr": atr, "plus": plus, "minus": minus, "adx": wilder(100 * (plus - minus).abs() / (plus + minus), 14), "rsi2": rsi(c, 2),
                "rsi14": rsi(c, 14), "v20": sma(v, 20), "v50": sma(v, 50), "place": (c - l) / (h - l).where(h > l),
                "low10": l.rolling(10).min(), "high20": h.rolling(20).max().shift(), "high252": h.rolling(252).max(), "low252": l.rolling(252).min(),
                "vwap": (typical * v).rolling(21).sum() / v.rolling(21).sum(), "green": v.where(c > o, 0.0).rolling(21).sum(),
                "red": v.where(c < o, 0.0).rolling(21).sum(), "rs": 100 * strength.where(t.can).rank(axis=1, pct=True)}


# ---------------------------------------------------------------- W: the swing setups
@dataclass
class Setup:
    """When to buy at the next open, and how to leave. Levels are those of the evening of the signal."""
    signal: pd.DataFrame
    stop: float                                          # ATRs below the price paid ...
    line: pd.DataFrame | None = None                     # ... or this level, whichever is closer
    goal: float | pd.DataFrame | None = None             # first target: ATRs above the price paid, or a level
    part: float = 0.5                                    # share sold there
    goal2: float | pd.DataFrame | None = None            # second target: ATRs above the price paid, or a distance
    trail: float | str | None = None                     # after the first target: ATRs below the close, or the low of ten days
    out: pd.DataFrame | None = None                      # leave at the next open
    later: pd.DataFrame | None = None                    # the same, but only after the first target
    hold: int = 10 ** 6                                  # sessions at most
    late: tuple[int, float] | None = None                # after so many sessions a stop this far below the highest close
    any_market: bool = False                             # also with the S&P 500 below its 200-day average


def setups(t: Table, m: dict) -> dict[str, Setup]:
    o, h, l, c, v = (t.x[k] for k in ("open", "high", "low", "close", "volume"))
    rising = lambda y, n=5: y > y.shift(n)
    e9, e10, e20, e21, s50, s150, s200 = (m[k] for k in ("e9", "e10", "e20", "e21", "s50", "s150", "s200"))
    atr, rs, busy, breakout = m["atr"], m["rs"], v > m["v20"], c > m["high20"]
    ever = lambda y, n: y.astype(float).rolling(n).max() > 0
    twice = lambda y: y & y.shift(fill_value=False)
    s = {}
    s["W03"] = Setup((e9 > e21) & (e9.shift() <= e21.shift()) & (c > s50) & (s50 >= s50.shift(5)) & busy & (m["adx"] > 20)
                     & m["rsi14"].ge(50) & m["rsi14"].le(70), 1.5, e21, 1.5, 0.5, 3.0, 1.5, out=e9 < e21)
    s["W04"] = Setup((c > s200) & m["rsi14"].ge(40) & m["rsi14"].le(50) & (m["rsi14"].rolling(10).max() > 70) & (c > e21) & rising(e21)
                     & (v < m["v20"]) & (m["place"] >= 0.4) & (m["adx"] > 20), 2.0, m["low10"], 1.5, 1.0, out=m["rsi14"] > 70, late=(5, 0.05))

    signal, floor, wide = pd.DataFrame(False, c.index, c.columns), pd.DataFrame(np.nan, c.index, c.columns), h / l - 1
    for n in range(5, 16):                               # a base of n sessions that ended yesterday; the longest one counts
        top, bottom = h.shift().rolling(n).max(), l.shift().rolling(n).min()
        low, high = l.shift(n + 21).rolling(43).min(), h.shift().rolling(n + 63).max()          # the leg began 21 to 63 sessions before it
        fits = ((high / low >= 1.3) & (top - bottom <= 0.1 * (high - low)) & (wide.shift().rolling(n).mean() < wide.shift(n + 1).rolling(20).mean())
                & ((c >= e20).astype(float).shift().rolling(n).min() == 1) & rising(e20).shift(fill_value=False) & (c > top))
        signal, floor = signal | fits, floor.where(~fits, bottom)
    s["W11"] = Setup(signal & (rs >= 90) & (v >= 1.5 * m["v50"]), 1.5, floor, 2.0, 0.5, trail=1.5, later=c < e10, hold=25)

    strong = (c > s50) & (c > s200) & rising(s50) & rising(s200) & (rs >= 80)
    for n in (63, 126, 252):
        strong = strong & (m[f"r{n}"] > 0) & m[f"r{n}"].gt(t.spy / t.spy.shift(n) - 1, axis=0)
    s["W12"] = Setup(strong & (((l <= e21) & (c > e21)) | (breakout & ~ever(breakout.shift(fill_value=False), 5))), 2.0, None, 2.5, 0.5, trail="low10",
                     out=m["r63"] < 0)
    s["W13"] = Setup((e10 > e21) & (e21 > s50) & (s50 > s200) & rising(e10) & rising(e21) & rising(s50) & rising(s200)
                     & ((c / e10 - 1).abs() <= 0.05) & busy & (rs >= 70), 1.5, e21, 2.5, 0.5, out=(e10 < e21) | (c < s50))
    gap = m["plus"] - m["minus"]
    s["W14"] = Setup((m["adx"] > 25) & rising(m["adx"], 3) & (gap > 0) & rising(gap, 1) & (c > s50) & (m["place"] >= 0.5) & busy, 1.5, None, 2.0, 0.5,
                     trail=1.5, out=gap < 0, later=m["adx"] < 20)
    met = sum(y.astype(int) for y in ((c > s150) & (c > s200), s150 > s200, rising(s200, 21), (s50 > s150) & (s50 > s200), c > s50,
                                      c >= 1.3 * m["low252"], c >= 0.75 * m["high252"], rs >= 70))
    s["W16"] = Setup((met == 8) & ~ever((met == 8).shift(fill_value=False), 20) & (met.shift().rolling(20).min() <= 6), 1.5, s50, 2.0, 1 / 3,
                     trail="low10", out=(c < s50) | (met < 8))
    s["W17"] = Setup((c > m["vwap"]) & rising(m["vwap"]) & (m["green"] > 1.5 * m["red"]) & (c > s50) & (rs >= 70)
                     & ((l <= m["vwap"] + 0.5 * atr) | breakout), 1.5, m["vwap"], 2.0, 0.5, trail=1.5, out=twice(c < m["vwap"]))
    s["W18"] = Setup(breakout & (m["r21"] > 0) & rising(m["r21"]) & (v > 1.4 * m["v50"]) & (c > s50) & (rs >= 70), 1.5, None, 2.0, 0.5,
                     trail="low10", out=m["r21"] < 0)
    s["W19"] = Setup(breakout & (v > 1.3 * m["v50"]) & (c > s50) & rising(s50) & (rs >= 60), 2.0, out=c < m["low10"].shift())

    signal, peak, depth = pd.DataFrame(False, c.index, c.columns), floor * np.nan, floor * np.nan
    for n in range(3, 11):                               # the high of the last eleven sessions was n sessions ago
        high, low = h.shift(n), l.rolling(n).min()
        holds = ((c >= s50).astype(float).rolling(n).min() == 1) & rising(s50) | ((c >= e21).astype(float).rolling(n).min() == 1) & rising(e21)
        fits = ((high == h.rolling(11).max()) & (high >= 0.95 * m["high252"].shift(n)) & (low <= 0.97 * high) & (low >= 0.90 * high)
                & (v.shift().rolling(n - 1).mean() < m["v20"].shift(n)) & holds)
        signal, peak, depth = signal | fits, peak.where(~fits, high), depth.where(~fits, 2 * (high - low))
    s["W21"] = Setup(signal & (m["place"] >= 0.5) & busy, 1.5, None, peak, 0.5, depth, 1.5)
    s["W22"] = Setup((c > s200) & (m["rsi2"] < 10) & (o >= l.shift()) & (o.shift() >= l.shift(2)) & (c >= 1.05 * m["low252"]), 2.0,
                     out=(m["rsi2"] > 70) | (c < s200), hold=5, any_market=True)
    near = np.minimum((l - e20).abs(), (l - s50).abs()) <= atr
    s["W23"] = Setup((c > s50) & (e20 > s50) & rising(e20) & rising(s50) & (rs >= 96) & near & (m["place"] >= 0.5) & busy, 1.5, e20, 2.0, 0.5,
                     trail=1.5, out=twice(c < s50))
    return s


def charge(money: float, times: float) -> float:
    """One order: US$1, at most 1% of it, and the slippage."""
    return times * (min(1.0, 0.01 * money) + DRAG * money)


def swing(t: Table, m: dict, s: Setup, span: tuple[str, str], times: float = 1) -> tuple[np.ndarray, list[float]]:
    """Value of the pot at every close, starting at 1 the evening before; what every trade made for each dollar put in. Bought at
    the open after the signal, the strongest first; inside a day the stop comes before the target; what is decided at a
    close is done at the next open."""
    to = lambda f: None if f is None else f.to_numpy(float)
    o, h, l, c, atr, rs, low10 = (to(f) for f in (t.x["open"], t.x["high"], t.x["low"], t.x["close"], m["atr"], m["rs"], m["low10"]))
    signal = (s.signal & t.can & m["rs"].notna() & (m["atr"] > 0)).to_numpy()
    up, out, later, line = t.up.to_numpy(), to(s.out), to(s.later), to(s.line)
    goal, goal2 = (to(g) if isinstance(g, pd.DataFrame) else g for g in (s.goal, s.goal2))
    a, z = t.days.searchsorted(pd.Timestamp(span[0])), t.days.searchsorted(pd.Timestamp(span[1]), "right") - 1
    last = len(c) - 1 - np.isfinite(c[::-1]).argmax(0)                    # the last day a stock has a price
    cash, held, value, made = float(POT), {}, [float(POT)], []

    def sell(k: int, share: float, price: float):
        nonlocal cash
        p = held[k]
        n = p["left"] if share == 1 else p["all"] * share
        money = n * price
        cash += money - charge(money, times)
        p["got"] += money - charge(money, times)
        p["left"] -= n
        if share == 1:
            made.append(held.pop(k)["got"] / p["paid"] - 1)

    for i in range(a, z + 1):
        for k in list(held):
            if i > last[k]:
                sell(k, 1, c[last[k], k])
            elif held[k]["leave"]:
                sell(k, 1, o[i, k])
        if up[i - 1] or s.any_market:
            found = [k for k in np.flatnonzero(signal[i - 1]) if k not in held and i <= last[k]]
            for k in sorted(found, key=lambda k: -rs[i - 1, k])[:max(SLOTS - len(held), 0)] if len(held) < SLOTS else []:
                price, reach = o[i, k], atr[i - 1, k]
                stop = price - s.stop * reach
                if line is not None:
                    stop = np.fmax(stop, line[i - 1, k])
                money = min(RISK * value[-1] / (1 - stop / price), value[-1] / SLOTS, cash / (1 + times * (0.01 + DRAG))) if stop < price else 0.0
                if money < value[-1] / SLOTS / 10:
                    continue
                level = lambda g: np.inf if g is None else price + g * reach if np.isscalar(g) else g[i - 1, k]
                first = level(goal)
                second = np.inf if goal2 is None else price + (goal2 * reach if np.isscalar(goal2) else goal2[i - 1, k])
                cash -= money + charge(money, times)
                held[k] = {"all": money / price, "left": money / price, "paid": money + charge(money, times), "got": 0.0, "stop": stop, "first": first,
                           "second": second, "done": first <= price, "days": 0, "top": 0.0, "leave": False}
        for k in list(held):
            p = held[k]
            if l[i, k] <= p["stop"]:
                sell(k, 1, min(o[i, k], p["stop"]))
                continue
            if not p["done"] and h[i, k] >= p["first"]:
                p["done"] = True
                sell(k, s.part, max(o[i, k], p["first"]))
                if s.part == 1:
                    continue
            if p["done"] and h[i, k] >= p["second"]:
                sell(k, 1, max(o[i, k], p["second"]))
                continue
            p["days"] += 1
            p["top"] = max(p["top"], c[i, k])
            if p["done"] and s.trail is not None:
                p["stop"] = np.fmax(p["stop"], low10[i, k] if s.trail == "low10" else c[i, k] - s.trail * atr[i, k])
            if s.late and p["days"] >= s.late[0]:
                p["stop"] = max(p["stop"], p["top"] * (1 - s.late[1]))
            p["leave"] = bool(p["days"] >= s.hold or out is not None and out[i, k] > 0 or p["done"] and later is not None and later[i, k] > 0)
        worth = sum(p["left"] * c[min(i, last[k]), k] for k, p in held.items())
        cash += worth * earlier.DIVIDEND / 252
        value.append(cash + worth)
    return np.array(value) / POT, made


# ---------------------------------------------------------------- M: Stocks on the Move
def slopes(c: np.ndarray, n: int = 90) -> np.ndarray:
    """(1 + slope) ** 252 times R squared of a line through the last n logarithms of the price."""
    y, x = np.log(c), np.arange(n) - (n - 1) / 2
    out = np.full(c.shape, np.nan)
    for i in range(n - 1, len(c)):
        w = y[i - n + 1:i + 1]
        slope, spread = x @ w / (x @ x), ((w - w.mean(0)) ** 2).sum(0)
        with np.errstate(invalid="ignore", divide="ignore"):
            out[i] = (1 + slope) ** 252 * slope ** 2 * (x @ x) / spread
    return out


def on_the_move(t: Table, span: tuple[str, str], times: float = 1) -> np.ndarray:
    """Average of ten pots that start one session after the other, as the day of the week is arbitrary. Orders at the open after
    the close they are decided at."""
    c, o = t.x["close"].to_numpy(), t.x["open"].to_numpy()
    score, average = slopes(c), t.x["close"].rolling(100).mean().to_numpy()
    atr, can, up = wilder(true_range(t.x), 20).to_numpy(), t.can.to_numpy(), t.up.to_numpy()
    a, z = t.days.searchsorted(pd.Timestamp(span[0])), t.days.searchsorted(pd.Timestamp(span[1]), "right") - 1
    last, lines = len(c) - 1 - np.isfinite(c[::-1]).argmax(0), []
    for s in range(10):
        cash, held, value = float(POT), {}, [float(POT)]

        def trade(k: int, money: float, price: float):   # money above zero buys
            nonlocal cash
            cash -= money + charge(abs(money), times)
            held[k] = held.get(k, 0.0) + money / price

        for i in range(a, z + 1):
            for k in [k for k in held if i > last[k]]:
                trade(k, -held[k] * c[last[k], k], c[last[k], k])
                del held[k]
            if i - a >= s and (i - a - s) % 5 == 0:
                j = i - 1
                known = np.flatnonzero(can[j] & np.isfinite(score[j]) & np.isfinite(atr[j]) & (i <= last))
                order = known[np.argsort(-score[j, known], kind="stable")]
                best = [k for k in order[:int(len(order) * 0.2)] if c[j, k] >= average[j, k]]
                pot = cash + sum(n * o[i, k] for k, n in held.items())
                for k in [k for k in held if k not in set(best)]:
                    trade(k, -held[k] * o[i, k], o[i, k])
                    del held[k]
                if up[j]:
                    size = {k: pot * 0.001 / atr[j, k] * o[i, k] for k in best}
                    if (i - a - s) % 10 == 0:            # every other week the sizes are set anew, the largest cuts first
                        for k in sorted(held, key=lambda k: size[k] - held[k] * o[i, k]):
                            move = size[k] - held[k] * o[i, k]
                            move = min(move, cash / (1 + times * (0.01 + DRAG)))
                            if abs(move) > 1:
                                trade(k, move, o[i, k])
                    for k in best:
                        if k not in held:
                            money = min(size[k], cash / (1 + times * (0.01 + DRAG)))
                            if money < 10:
                                break
                            trade(k, money, o[i, k])
            worth = sum(n * c[i, k] for k, n in held.items())
            cash += worth * earlier.DIVIDEND / 252
            value.append(cash + worth)
        lines.append(np.array(value) / POT)
    return np.mean(lines, axis=0)


# ---------------------------------------------------------------- F: TQQQ For The Long Term
def fund_of_the_day(d: dict) -> pd.Series:
    """The one fund to hold, decided at each close."""
    c = {n: one(d, n) for n in FUNDS}
    r = {n: rsi(c[n], 10) for n in ("TQQQ", "SPXL", "SPY", "SQQQ", "TLT")}
    above = c["SPY"] > c["SPY"].rolling(200).mean()
    hot = (r["TQQQ"] > 79) | (r["SPXL"] > 80)
    weak = c["TQQQ"] < c["TQQQ"].rolling(20).mean()
    pick = np.select([above & hot, above, r["TQQQ"] < 31, r["SPY"] < 30, weak & (r["SQQQ"] >= r["TLT"]), weak, r["SQQQ"] < 31],
                     ["UVXY", "TQQQ", "TECL", "UPRO", "SQQQ", "TLT", "SQQQ"], "TQQQ")
    return pd.Series(pick, d["days"])


def one_fund(d: dict, pick: pd.Series, span: tuple[str, str], times: float = 1, at_close: bool = False) -> tuple[np.ndarray, int]:
    """Value of a pot of 1 at every open (`at_close`: every close) that always holds the fund decided at the close before."""
    price = pd.DataFrame({n: one(d, n, "close" if at_close else "open") for n in FUNDS})
    a, z = d["days"].searchsorted(pd.Timestamp(span[0])), d["days"].searchsorted(pd.Timestamp(span[1]), "right") - 1
    p, names = price.to_numpy(), list(price.columns)
    want = [names.index(n) for n in pick.shift(0 if at_close else 1).fillna("TQQQ")]
    pot, line, moves, held = float(POT), [1.0], 0, -1
    for i in range(a, z):
        if want[i] != held:
            sides = 2 if held >= 0 else 1
            pot -= sides * charge(pot, times)
            held, moves = want[i], moves + 1
        pot *= p[i + 1, held] / p[i, held] + (earlier.DIVIDEND / 252 if names[held] != "UVXY" else 0)
        line.append(pot / POT)
    return np.array(line), moves


# ---------------------------------------------------------------- B: a coin above its 50-day average
def above_average(coin: str, span: tuple[str, str], times: float = 1, n: int = 50) -> dict:
    t, days = base.coins(), pd.date_range(*span)
    price, close = t["open"][coin], t["close"][coin]
    on = (close > close.rolling(n).mean()).shift(fill_value=False).astype(float)                   # known the evening before
    r = (1 + on.shift().fillna(0) * price.pct_change().fillna(0)) * (1 - on.diff().abs().fillna(0) * earlier.MAIN * times) - 1
    r = r[days[0]:days[-1]].copy()
    r.iloc[0] = -on[days[0]] * earlier.MAIN * times
    first = lambda s: (s / s.iloc[0]).to_numpy()
    fund = first(base.market()["fund"].reindex(days - pd.Timedelta(days=1), method="ffill"))
    others = {"the coin": first(price.reindex(days)), "S&P 500": fund}
    v = base.verdict((1 + r).cumprod().to_numpy(), others, ["the coin"], 7, (days[-1] - days[0]).days / 365.25)
    return v | {"share_of_days": round(100 * float(on[days].mean())), "trades": int(on[days].diff().abs().sum())}


# ---------------------------------------------------------------- run
def rivals(t: Table, span: tuple[str, str]) -> tuple[dict, float]:
    """The S&P 500 with dividends, and all stocks one could pick in equal parts; from the evening before the first day."""
    a, z = t.days.searchsorted(pd.Timestamp(span[0])), t.days.searchsorted(pd.Timestamp(span[1]), "right") - 1
    fund = base.market()["fund"].reindex(t.days, method="ffill").to_numpy()[a - 1:z + 1]
    grow = (t.x["close"] / t.x["close"].shift() + earlier.DIVIDEND / 252).to_numpy()[a:z + 1]
    return {"S&P 500": fund / fund[0], "all stocks": base.average(t.can.to_numpy()[a - 1:z], grow, 5)}, (t.days[z] - t.days[a - 1]).days / 365.25


def judge_stock(run, others: dict, years: float) -> dict:
    """`run(times)` gives the line at so many times the costs."""
    year = lambda v: round(float(100 * v[-1] ** (1 / years) - 100), 1)
    line = run(1)
    free = base.verdict(run(0), others, base.MARKETS["stock"], 5, years)
    return base.verdict(line, others, base.MARKETS["stock"], 5, years) | {"no_cost": free["year"], "no_cost_t": free["t"], "double_cost": year(run(2))}


def trades(made: list[float]) -> dict:
    return {"trades": len(made), "won": round(100 * float(np.mean(np.array(made) > 0))) if made else None,
            "a_trade": round(100 * float(np.mean(made)), 2) if made else None}


def family_w(t: Table, span: tuple[str, str], only=None) -> dict:
    m, (others, years) = measures(t), rivals(t, span)
    return {k: judge_stock(lambda times: swing(t, m, s, span, times)[0], others, years) | trades(swing(t, m, s, span)[1])
            for k, s in setups(t, m).items() if only is None or k in only}


def rule_m(t: Table, span: tuple[str, str]) -> dict:
    others, years = rivals(t, span)
    return judge_stock(lambda times: on_the_move(t, span, times), others, years)


def rule_f(d: dict, span: tuple[str, str]) -> dict:
    pick, days, markets = fund_of_the_day(d), d["days"], ["S&P 500", "Nasdaq-100"]
    a, z = days.searchsorted(pd.Timestamp(span[0])), days.searchsorted(pd.Timestamp(span[1]), "right") - 1
    years = (days[z] - days[a]).days / 365.25

    def held(name: str, what: str, dividends: float) -> np.ndarray:
        p = (one(d, name, what) * (1 + dividends / 252) ** np.arange(len(days))).to_numpy()[a:z + 1]
        return p / p[0]

    def judge(times: float, what: str = "open") -> dict:
        line, moves = one_fund(d, pick, span, times, what == "close")
        return base.verdict(line, {"S&P 500": held("SPY", what, earlier.DIVIDEND), "Nasdaq-100": held("QQQ", what, NASDAQ)}, markets, 5, years) | {"moves": moves}
    tqqq = held("TQQQ", "open", earlier.DIVIDEND)
    return judge(1) | {"no_cost": judge(0)["year"], "double_cost": judge(2)["year"], "same_close": judge(1, "close"),
                       "TQQQ_held": round(float(100 * tqqq[-1] ** (1 / years) - 100), 1),
                       "TQQQ_worst": round(float(100 * (tqqq / np.maximum.accumulate(tqqq) - 1).min()), 1),
                       "days_in": {k: int(n) for k, n in pick.iloc[a - 1:z].value_counts().items()}}


def run(phase: str) -> dict:
    n = ("first", "second").index(phase)
    done = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    if phase == "second":
        assert "second" not in done or not set(done["second"]) - {"G"}, "the second period is opened once"
        sits = {k for k, r in done["first"].items() if k != "G" and r["sits"]}
    else:
        sits = set(NAMES) - RARE
    d, got = load(), {}
    if "F" in sits:
        got["F"] = rule_f(d, PERIOD["F"][n])
    if sits & {k for k in NAMES if k[0] in "MW"}:
        t = stocks(d)
        if "M" in sits:
            got["M"] = rule_m(t, PERIOD["M"][n])
        got |= family_w(t, PERIOD["W"][n], sits)
        wide = family_w(stocks(d, wide=True), PERIOD["W"][n], sits)
        for k, r in wide.items():
            got[k]["2000_most_traded"] = {x: r[x] for x in ("year", "worst", "t", "beat", "no_cost", "no_cost_t", "trades", "won")}
    for k, coin in (("B1", "BTC"), ("B2", "ETH")):
        if k in sits:
            got[k] = above_average(coin, PERIOD["B"][n]) | {"no_cost": above_average(coin, PERIOD["B"][n], 0)["year"]}
    for r in got.values():
        r["sits" if n == 0 else "pass"] = bool(r["t"] >= (PASS if n else GATE) and r["money"])
    done[phase] = done.get(phase, {}) | got
    OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return got


if __name__ == "__main__":
    if sys.argv[1] == "fetch":
        fetch()
    else:
        for key, r in run(sys.argv[1]).items():
            print(f"{key:4s}{NAMES[key]:24s}", {k: v for k, v in r.items() if k not in ("same_close", "days_in", "2000_most_traded")})
