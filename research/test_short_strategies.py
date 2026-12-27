"""Runs research/PREREG_2026-12-27_short_strategies.md exactly. Do not change definitions here
without a new pre-registration.

  python -m research.test_short_strategies fetch    # download the prices (cached, about five minutes)
  python -m research.test_short_strategies dev      # development period
  python -m research.test_short_strategies locked   # locked period, development passers only, once
"""
from __future__ import annotations

import gzip
import io
import json
import re
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
CACHE = HERE / "cache"
OUT = HERE / "results_2026-12-27.json"
PERIOD = {"dev": {"coin": ("2019-04-01", "2022-12-31"), "stock": ("1990-10-16", "2009-12-31")},
          "locked": {"coin": ("2023-01-02", "2026-11-30"), "stock": ("2010-01-01", "2026-12-24")}}
COIN, MAIN, FEE = 0.002, 0.0015, 0.001   # cost of one side: other coins; Bitcoin and Ether; a resting order (fee only)
INDEX, SHARE = 0.0005, 0.001             # cost of one side: an S&P 500 ETF; single US stocks
DIVIDEND = 0.013                         # S&P 500 dividends a year after 30% tax, earned only while invested
SIZE, HISTORY = 20, 60                   # coins in the universe; days of prices a coin needs to be in it
STEPS, REACH = 20, 1.2                   # grid: steps between the starting price / 1.2 and the starting price x 1.2
PEGGED = set("AEUR AUD BFUSD BKRW BUSD DAI EUR EURI FDUSD GBP KGST PAX PAXG RLUSD RWUSD SUSD TUSD U USD1 USDC USDE "
             "USDP USDS USDSB USDSOLD UST XAUT XUSD BETH BNSOL WBETH WBTC".split())
NAMES = {"C1": "每週揀最強 5 隻幣", "C2": "每週撈跌得最多 5 隻", "C3": "20 日突破跟勢", "C4": "升勢中急跌撈底",
         "C5": "成交量爆升追入", "C6": "4 星期升緊先揸", "C7": "網格(比特幣+以太幣)",
         "S1": "月尾月頭先入市", "S2": "7 日低位買、高位賣", "S3": "VIX 急升撈底", "S4": "每月揀最強 5 隻大股"}
BINANCE = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
VIX = "https://raw.githubusercontent.com/datasets/finance-vix/main/data/vix-daily.csv"


# ---------------------------------------------------------------- data
def fetch() -> None:
    import requests
    from requests.adapters import HTTPAdapter, Retry
    from hkstock.sentiment import SOURCE
    web = requests.Session()
    web.mount("https://", HTTPAdapter(pool_maxsize=24, max_retries=Retry(5, backoff_factor=0.5, status_forcelist=(500, 502, 503, 504))))

    def get(url: str) -> bytes:
        r = web.get(url, timeout=60)
        r.raise_for_status()
        return r.content

    def listing(prefix: str, tag: str) -> list[str]:
        out, marker = [], ""
        while True:
            x = get(f"{BINANCE}?delimiter=/&prefix={prefix}&marker={marker}").decode()
            out += re.findall(tag, x)
            more = re.search(r"<NextMarker>([^<]+)</NextMarker>", x)
            if not more:
                return out
            marker = more.group(1)

    def bars(key: str) -> list[tuple]:
        z = zipfile.ZipFile(io.BytesIO(get(f"{BINANCE}/{key}")))
        rows = (line.split(",") for line in z.read(z.namelist()[0]).decode().splitlines())
        return [(int(v[0]) // (1000 if len(v[0]) > 13 else 1), *map(float, v[1:5]), float(v[7])) for v in rows if v[0].isdigit()]

    CACHE.mkdir(parents=True, exist_ok=True)
    root = "data/spot/monthly/klines/"
    files = lambda pair, step: listing(f"{root}{pair}/{step}/", r"<Key>([^<]+\.zip)</Key>")
    pairs = [p for p in listing(root, rf"<CommonPrefixes><Prefix>{root}([^/<]+)/</Prefix>") if p.isascii() and p.endswith("USDT")]
    base = {p[:-4] for p in pairs}
    leveraged = {b for b in base if b.endswith(("BULL", "BEAR")) or b.endswith("UP") and b[:-2] + "DOWN" in base
                 or b.endswith("DOWN") and b[:-4] + "UP" in base}
    keep = [p for p in pairs if p[:-4] not in leveraged | PEGGED]
    with ThreadPoolExecutor(24) as pool:
        todo = [(p[:-4], k) for p, ks in zip(keep, pool.map(lambda p: files(p, "1d"), keep)) for k in ks]
        rows = [(c, *r) for (c, _), rs in zip(todo, pool.map(lambda a: bars(a[1]), todo)) for r in rs]
        for c in ("BTC", "ETH"):
            a = np.array([r[:5] for rs in pool.map(bars, files(c + "USDT", "15m")) for r in rs])
            np.save(CACHE / f"{c}_15m.npy", a[np.unique(a[:, 0], return_index=True)[1]])
    d = pd.DataFrame(rows, columns=["coin", "day", "open", "high", "low", "close", "usd"])
    d["day"] = pd.to_datetime(d.day, unit="ms").dt.normalize()
    d.drop_duplicates(["coin", "day"]).sort_values(["coin", "day"]).to_pickle(CACHE / "coins.pkl")

    wheel = next(u["url"] for u in json.loads(get("https://pypi.org/pypi/skfolio/1.18.5/json"))["urls"] if u["filename"].endswith(".whl"))
    z = zipfile.ZipFile(io.BytesIO(get(wheel)))
    table = lambda n: pd.read_csv(io.BytesIO(gzip.decompress(z.read(f"skfolio/datasets/data/{n}.csv.gz"))), index_col=0, parse_dates=True)
    table("sp500_dataset").to_pickle(CACHE / "shares.pkl")
    old = table("sp500_index").iloc[:, 0]
    new = pd.Series({pd.Timestamp(p["x"], unit="ms").normalize(): p["y"] for p in json.loads(get(SOURCE))["market_momentum_sp500"]["data"]})
    spx = pd.concat([old, new[new.index > old.index[-1]]])
    spx[~spx.index.duplicated()].sort_index().to_pickle(CACHE / "spx.pkl")
    pd.read_csv(io.BytesIO(get(VIX)), index_col=0, parse_dates=True)["CLOSE"].to_pickle(CACHE / "vix.pkl")
    print(f"{d.coin.nunique()} coins, {len(todo)} files, {d.day.min().date()} to {d.day.max().date()}; S&P 500 to {spx.index[-1].date()}")


def coin_tables(d: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Day by coin tables. A break in trading ends a coin; what trades afterwards is a new one (many came back
    with a different number of units, so the price is not comparable)."""
    first = d.groupby("coin").day.transform("min")
    d = d[~(d.coin.str.endswith("B") & (first >= "2026-01-01"))].copy()          # shares sold as tokens
    part = (d.groupby("coin").day.diff().dt.days > 1).groupby(d.coin).cumsum()
    d["coin"] = d.coin + part.map(lambda n: f"#{n + 1}" if n else "")
    return {k: d.pivot(index="day", columns="coin", values=k).asfreq("D") for k in ("open", "close", "usd")}


# ---------------------------------------------------------------- the pot
def replay(days, price, act, cost, last=None):
    """Value of a pot of 1 after each day's trades, the share invested, and how much was bought and sold (in pots).
    `act(i, pot, worth, cash)` returns the money wanted in every coin whose holding changes; it may use rows before i
    only. A coin that has stopped trading is sold at its last price."""
    cash, held, line, traded, invested = 1.0, {}, [], 0.0, 0.0
    for i in days:
        for c in [c for c in held if np.isnan(price[i, c])]:
            cash += held.pop(c) * last[i, c] * (1 - cost)
        worth = {c: u * price[i, c] for c, u in held.items()}
        pot = cash + sum(worth.values())
        for c, money in act(i, pot, dict(worth), cash).items():
            move = money - worth.pop(c, 0.0)
            cash -= move + abs(move) * cost
            traded += abs(move) / pot
            held.pop(c, None)
            if money > 0:
                held[c], worth[c] = money / price[i, c], money
        line.append(cash + sum(worth.values()))
        invested += sum(worth.values()) / line[-1]
    return np.array(line), invested / len(line), traded


def spread(weights, on, cost):
    """On the days in `on`, move the whole pot to the wanted shares. The cost comes out of the pot first."""
    def act(i, pot, worth, cash):
        if not on[i]:
            return {}
        want, after = weights(i), pot
        for _ in range(30):
            after = pot - cost * sum(abs(want.get(c, 0.0) * after - worth.get(c, 0.0)) for c in want.keys() | worth.keys())
        return {c: want.get(c, 0.0) * after for c in sorted(want.keys() | worth.keys())}
    return act


def signals(enter, leave, share, cost, first, hold=None):
    """Put `share` of the pot in each entry signal, the largest `first` in front while there is room; sell at an exit
    signal, or after `hold` days."""
    since = {}

    def act(i, pot, worth, cash):
        out = {c: 0.0 for c in worth if (i - since[c] >= hold if hold else leave[i - 1, c])}
        cash += sum(worth[c] for c in out) * (1 - cost)
        room = round(1 / share) - len(worth) + len(out)
        new = [c for c in np.flatnonzero(enter[i - 1]) if c not in worth]
        for c in sorted(new, key=lambda c: -first[i - 1, c])[:room]:
            money = min(share * pot, cash / (1 + cost))
            if money < 0.01 * pot:
                break
            out[c], since[c] = money, i
            cash -= money * (1 + cost)
        return out
    return act


def best(score, n, share, price, above=-np.inf):
    """The n highest scores on the day before, if they still trade."""
    def weights(i):
        s = score[i - 1]
        good = [c for c in np.flatnonzero(s > above) if not np.isnan(price[i, c])]
        return {c: share for c in sorted(good, key=lambda c: -s[c])[:n]}
    return weights


# ---------------------------------------------------------------- strategies
def rsi2(p):
    d = p.diff()
    mean = lambda x: x.ewm(alpha=0.5, adjust=False).mean()
    return 100 - 100 / (1 + mean(d.clip(lower=0)) / mean(-d.clip(upper=0)))


def coin_strategy(key, t, days, times=1):
    """C1 to C6: bought and sold at 00:00 UTC, on signals from the day that has just ended. "all": the universe in
    equal parts, set again each Monday."""
    names = [c for c in t["close"] if c not in ("BTC", "ETH")]
    o, c, usd = (t[k][names] for k in ("open", "close", "usd"))
    old_enough = c.notna().rolling(HISTORY).sum() == HISTORY
    big = usd.rolling(30).median().where(old_enough).rank(axis=1, ascending=False, method="first") <= SIZE
    past = lambda n: (c / c.shift(n) - 1).where(big).to_numpy()
    monday, price, cost = o.index.day_of_week == 0, o.to_numpy(), COIN * times
    if key == "all":
        every = best(big.astype(float).to_numpy(), SIZE, 1.0, price, 0.0)
        act = spread(lambda i: (lambda w: {c: 1 / len(w) for c in w})(every(i)), monday, cost)
    elif key == "C1":
        act = spread(best(past(28), 5, 0.2, price, 0.0), monday, cost)
    elif key == "C2":
        act = spread(best(-past(7), 5, 0.2, price), monday, cost)
    elif key == "C6":
        act = spread(best(past(28), SIZE, 1 / SIZE, price, 0.0), monday, cost)
    else:
        can_buy, hold = big & o.shift(-1).notna(), None
        if key == "C3":
            enter, leave, share, first = c > c.shift().rolling(20).max(), c < c.shift().rolling(10).min(), 1 / SIZE, past(28)
        elif key == "C4":
            low = rsi2(c)
            enter, leave, share, first = (c > c.rolling(200).mean()) & (low < 10), c > c.rolling(5).mean(), 0.1, -low.to_numpy()
        else:
            jump = usd / usd.shift().rolling(20).mean()
            enter, leave, share, first, hold = (jump >= 3) & (c / c.shift() - 1 >= 0.05), c.isna(), 0.1, jump.to_numpy(), 5
        act = signals((enter & can_buy).to_numpy(), leave.to_numpy(), share, cost, first, hold)
    a, z = o.index.get_indexer([days[0], days[-1]])
    line, invested, traded = replay(range(a, z + 1), price, act, cost, c.ffill().shift().to_numpy())
    return pd.Series(line, days), invested, traded


def grid(bars, days, times=1):
    """C7, one coin: a spot grid of 20 equal-ratio steps from price / 1.2 to price x 1.2, set up again on the first of
    each month. Each step has its own money: it buys at its lower line and sells at its upper line."""
    fee, main = FEE * times, MAIN * times
    at = np.searchsorted(bars[:, 0], days.as_unit("ms").asi8)
    daily, fresh = set(at), {n for n, d in zip(at, days) if d.day == 1 or d == days[0]}
    units, money, lines = np.zeros(STEPS), np.full(STEPS, 1 / STEPS), np.full(STEPS + 1, np.nan)
    price, pot, value, traded, invested = np.nan, 1.0, {}, 0.0, 0.0
    for n in range(at[0], at[-1] + 1):
        o, h, l, c = bars[n, 1:]
        path = [price, o] + ([] if n == at[-1] else [l, h, c] if c >= o else [h, l, c])
        for k, (a, b) in enumerate(zip(path, path[1:])):
            if b < a:
                hit = (money > 0) & (lines[:-1] <= a) & (lines[:-1] >= b)
                if hit.any():
                    traded += money[hit].sum() / pot
                    units[hit], money[hit] = money[hit] * (1 - fee) / lines[:-1][hit], 0.0
            elif b > a:
                hit = (units > 0) & (lines[1:] >= a) & (lines[1:] <= b)
                if hit.any():
                    got = units[hit] * lines[1:][hit]
                    traded += got.sum() / pot
                    units[hit], money[hit] = 0.0, got * (1 - fee)
            if k == 0 and n in fresh:
                pot = money.sum() + units.sum() * o * (1 - main)
                traded += units.sum() * o / pot + 0.5
                lines = o * REACH ** (np.arange(STEPS + 1) / (STEPS / 2) - 1)
                above = lines[:-1] >= o * (1 - 1e-9)
                units, money = np.where(above, pot / STEPS * (1 - main) / o, 0.0), np.where(above, 0.0, pot / STEPS)
            if k == 0 and n in daily:
                pot = value[n] = money.sum() + units.sum() * o
                invested += units.sum() * o / pot
        price = path[-1]
    return pd.Series([value[n] for n in at], days), invested / len(value), traded


def index_strategy(key, spx, vix):
    """S1 to S3: 1 on the days (close to close) when the money is in the S&P 500."""
    if key == "S1":                                  # the exchange calendar is known ahead, so nothing is late here
        month = spx.index.month
        place = pd.Series(1, spx.index).groupby(spx.index.to_period("M")).cumsum().to_numpy()
        closing = np.append(month[1:] != month[:-1], False)
        return pd.Series(((place <= 3) | closing).astype(float), spx.index)
    up = spx > spx.rolling(200).mean()
    if key == "S2":
        enter, leave = up & (spx == spx.rolling(7).min()), spx == spx.rolling(7).max()
    else:
        high = vix.reindex(spx.index).ffill()
        high = high >= 1.05 * high.rolling(10).mean()
        enter, leave = up & (high.rolling(3).sum() == 3), rsi2(spx) > 65
    state = pd.Series(np.nan, spx.index).mask(enter, 1.0).mask(leave, 0.0).ffill().fillna(0.0)
    return state.shift(2).fillna(0.0)                # signal at one close, traded at the next one


def share_strategy(p, days, times=1, n=5):
    """S4: on the first close of each month, the n strongest of the last 126 trading days up to the month before."""
    month = p.index.month
    on, price = np.append(True, month[1:] != month[:-1]), p.to_numpy()
    act = spread(best((p / p.shift(126) - 1).to_numpy(), n, 1 / n, price), on, SHARE * times)
    a, z = p.index.get_indexer([days[0], days[-1]])
    line, invested, traded = replay(range(a, z + 1), price, act, SHARE * times)
    return pd.Series(line, days), invested, traded


# ---------------------------------------------------------------- the verdict
def yearly(line):
    return 100 * line.iloc[-1] ** (365.25 / (line.index[-1] - line.index[0]).days) - 100


def judge(line, markets, others, weeks):
    """Every series starts at 1. The skill is the constant in a regression of the pot's weekly return on those of the
    markets it trades in: what is left after counting how much of each the pot held."""
    weekly = lambda s: s[weeks].pct_change().dropna().to_numpy()
    y, x = weekly(line), np.column_stack([np.ones(weeks.sum() - 1), *map(weekly, markets)])
    inverse = np.linalg.inv(x.T @ x)
    fit = inverse @ x.T @ y
    t = fit[0] / np.sqrt(((y - x @ fit) ** 2).sum() / (len(y) - x.shape[1]) * inverse[0, 0])
    year = yearly(line)
    return {"year": round(float(year), 1), "worst": round(float(100 * (line / line.cummax() - 1).min()), 1), "t": round(float(t), 2),
            "skill": round(float(100 * fit[0] * len(y) / ((line.index[-1] - line.index[0]).days / 365.25)), 1),
            "beat": {k: round(float(yearly(s)), 1) for k, s in others.items()},
            "pass": bool(t >= 2.0 and all(year > yearly(s) for s in others.values()))}


def results(phase, only=None):
    spx, vix = pd.read_pickle(CACHE / "spx.pkl"), pd.read_pickle(CACHE / "vix.pkl")
    fund = (1 + spx.pct_change().fillna(0) + DIVIDEND / 252).cumprod()        # the S&P 500 with dividends
    one = lambda s: s / s.iloc[0]
    todo = [k for k in NAMES if only is None or k in only]
    out = {}
    if any(k[0] == "C" for k in todo):
        t = coin_tables(pd.read_pickle(CACHE / "coins.pkl"))
        days = pd.date_range(*PERIOD[phase]["coin"])
        btc, eth = (one(t["open"][c].reindex(days)) for c in ("BTC", "ETH"))
        held = one(fund.reindex(days - pd.Timedelta(days=1), method="ffill").set_axis(days))
        coins = coin_strategy("all", t, days, 0)[0]
        for k in (k for k in todo if k[0] == "C"):
            if k == "C7":
                runs = []
                for times in (1, 2):
                    a, b = (grid(np.load(CACHE / f"{c}_15m.npy"), days, times) for c in ("BTC", "ETH"))
                    runs.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2))
            else:
                runs = [coin_strategy(k, t, days, times) for times in (1, 2)]
            out[k] = judge(runs[0][0], [btc, eth if k == "C7" else coins], {"比特幣": btc, "標普": held}, days.day_of_week == 0)
            out[k] |= extra(runs, days)
    stock = lambda s: s[PERIOD[phase]["stock"][0]:PERIOD[phase]["stock"][1]]
    for k in (k for k in todo if k in ("S1", "S2", "S3")):
        on, day = index_strategy(k, spx, vix), spx.pct_change() + DIVIDEND / 252
        runs = []
        for times, late in ((1, 0), (2, 0), (1, -1)):      # as set; double cost; traded at the close that gives the signal
            w = on.shift(late).ffill()
            r = stock(w * day - w.diff().abs() * INDEX * times)
            r.iloc[0] = 0.0                                  # the period starts at its first close
            runs.append(((1 + r).cumprod(), stock(w).mean(), stock(w).diff().abs().sum()))
        line = runs[0][0]
        out[k] = judge(line, [one(stock(fund))], {"標普": one(stock(fund))}, np.arange(len(line)) % 5 == 0) | extra(runs, line.index)
        if k != "S1":
            out[k]["same_close"] = round(yearly(runs[2][0]), 1)
    if "S4" in todo:
        p = pd.read_pickle(CACHE / "shares.pkl")
        days = stock(p).index
        runs = [share_strategy(p, days, times) for times in (1, 2)]
        all20 = share_strategy(p, days, 0, p.shape[1])[0]
        index = one(fund.reindex(days, method="ffill"))
        out["S4"] = judge(runs[0][0], [index, all20], {"20 隻平均": all20, "標普": index}, np.arange(len(days)) % 5 == 0) | extra(runs, days)
    return out


def extra(runs, days):
    years = (days[-1] - days[0]).days / 365.25
    return {"double_cost": round(yearly(runs[1][0]), 1), "invested": round(100 * runs[0][1]), "traded": round(runs[0][2] / years, 1),
            "from": str(days[0].date()), "to": str(days[-1].date())}


def run(phase: str) -> None:
    done = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    only = None
    if phase == "locked":
        if "locked" in done:
            raise SystemExit("locked period already run once")
        only = [k for k, r in done.get("dev", {}).items() if r["pass"]]
        if not only:
            raise SystemExit("nothing passed development: the locked period stays closed")
    done[phase] = results(phase, only)
    for k, r in done[phase].items():
        print(f"{k} {NAMES[k]}: 每年 {r['year']:+.1f}% 最大跌幅 {r['worst']:.0f}% t={r['t']:+.2f} 對比 {r['beat']} "
              f"兩倍費用 {r['double_cost']:+.1f}% 入市 {r['invested']}% 每年買賣 {r['traded']} 個本金 {'合格' if r['pass'] else '唔合格'}")
    OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    print("written", OUT)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "dev"
    fetch() if cmd == "fetch" else run(cmd)
