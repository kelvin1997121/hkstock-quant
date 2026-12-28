"""Runs research/PREREG_2026-12-28c_events.md exactly. Do not change definitions here without a new pre-registration.

  python -m research.test_short_strategies fetch    # S&P 500 and coins, if not there yet
  python -m research.train_hk fetch                 # Hong Kong stocks, if not there yet
  python -m research.event_rules fetch              # new listings, Fed dates, funding rates; mainland shares are 580 MB
  python -m research.event_rules first              # the first period of the six rules that have two
  python -m research.event_rules second             # once: the later period of those that passed, and N1 to N3
  python -m research.event_rules corrected          # N1 to N3 again: the first-day prices of the run before were wrong

The run called "second" was made with the program of commit c19131c8, which took the first-day prices of 28 listings from a
faulty column. See "Result" in the registration.
"""
from __future__ import annotations

import io
import json
import re
import sys
import tarfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from hkstock import market_days, paper
from research import test_short_strategies as earlier
from research import train_hk as hk
from research import train_system as base

CACHE, OUT = base.CACHE, Path(__file__).parent / "results_2026-12-28c.json"
RAW = "https://raw.githubusercontent.com/"
PANEL = RAW + "GZ-November/urop-hk-ipo/d7acc2d50f324ba3496c2d86c4c7448f38ad669e/"
TIERS = ("analysis/out/gap_completion/hist_ballot/ballot_tiers_2023_prefini_53.csv", "analysis/out/gap_completion/hist_ballot/ballot_tiers_2025_all113.csv",
         "pipeline/reports/data_gap_collection/allocation_tiers_all113_official.csv")
TEXTS = RAW + "Serenasnchen/hk-ipo-cornerstone/69c0a2f2022790af4dd6c29d04721cfdab3087d4/data/"
HSI = PANEL + "pipeline/prospectus_pipeline/data/market/aftermarket/hsi_bars.json"
NEWEST = RAW + "KTGH-3/hk-ipo-dashboard/56b1940e61b75bf66b2ea0e9974e1782779bd185/hk_ipo_history.json"
FED = RAW + "eismcsqr/invest-with-ai/30c615f94412f462f577ef56d843e53689a48a44/config/fomc_dates_provisional.csv"
MAINLAND = "https://github.com/chenditc/investment_data/releases/download/2026-12-25/qlib_bin.tar.gz"
TWIN = {"0386": "sh600028", "0728": "sh601728", "0857": "sh601857", "0883": "sh600938", "0939": "sh601939", "0941": "sh600941", "0981": "sh688981",
        "1088": "sh601088", "1211": "sz002594", "1398": "sh601398", "1898": "sh601898", "2318": "sh601318", "2359": "sh603259", "2600": "sh601600",
        "2628": "sh601628", "2899": "sh601899", "3328": "sh601328", "3750": "sz300750", "3968": "sh600036", "3988": "sh601988", "3993": "sh603993",
        "6160": "sh688235", "6690": "sh600690"}
PERIOD = {"N4": (("2010-01-01", "2022-12-31"), ("2023-01-01", "2026-09-30")), "D1": (("1990-10-16", "2009-12-31"), ("2010-01-01", "2026-12-24")),
          "D2": (("1994-02-03", "2016-12-30"), ("2017-01-03", "2026-12-24")), "H1": (("2009-07-02", "2017-12-29"), ("2018-01-02", "2026-08-31")),
          "K1": (("2020-07-06", "2022-12-31"), ("2023-01-02", "2026-11-30")), "K2": (("2020-07-06", "2022-12-31"), ("2023-01-02", "2026-11-30"))}
LISTED = ("2023-01-03", "2026-11-13")                    # N1 to N3: listings whose odds are official
HSI_END = "2026-09-30"
GATE, PASS = base.GATE, base.PASS                        # t of 2.0 to sit the second period, 2.5 to pass
POT = hk.POT                                             # HK$34,000
CHARGE, TOP, FINI = 0.010085, 1.2, "2023-12-01"          # brokerage and levies on a new share; money paid in advance; faster listings from
LATE = 0.003                                             # slippage when a new share is sold
NAMES = {"N1": "抽新股一手,開市賣", "N2": "抽新股一手,收市賣", "N3": "新股市旺先抽一手,開市賣", "N4": "新股首日收市買,一個月後賣",
         "D1": "期權結算週加注標普", "D2": "聯儲局雙數週加注標普", "H1": "買落後 A 股嘅 H 股", "K1": "買資金費率最低嘅幣", "K2": "資金費率唔高先揸比特幣同以太幣"}


# ---------------------------------------------------------------- data
def one_lot(text: str) -> tuple[int, float] | None:
    """Smallest application and the share of it that was allotted: the first row of the table in an allotment announcement."""
    number = lambda s: int(re.sub(r"\D", "", s))
    text = re.sub(r"=== page \d+ ===", " ", text)
    head = r"(?i)basis\s+of\s+(?:allotments?|allocations?)\s*(?:/\s*(?:ballot|allotment)|approx)|allotment\s*/\s*ballot"
    row = r"(?<![\d,.])(\d{1,3}(?:,\d{3})+|\d{1,7})\s+(\d{1,3}(?:,\s?\d{3})+|\d{1,7})\s+(.{3,420}?)(\d{1,3}(?:\.\d+)?)\s?%"
    for h in re.finditer(head, text):
        for m in re.finditer(row, text[h.end():h.end() + 2600], re.S):
            if re.search(r"(?i)share|unit|receive|nil", m[3]) and float(m[4]) <= 100:
                return number(m[1]), float(m[4]) / 100
    return None


def new_listings(get) -> tuple[pd.DataFrame, pd.DataFrame]:
    """All Main Board listings since 2009, and those since 2023 with the official odds of getting one lot."""
    code = lambda s: s.astype(str).str.extract(r"(\d+)")[0].astype(int)
    table = lambda name: pd.read_csv(io.BytesIO(get(PANEL + name)), low_memory=False)
    a, b = (table("analysis/out/overview_1994_2026/" + n) for n in ("hkex_ordinary_ipos_market_1994_2026.csv", "clean_33y_hkipo_panel_1994_2026.csv"))
    a = a.merge(b[["stock_code", "listing_date", "retail_sub_ratio_clean", "ir_open_pct", "ir_close_pct", "after_bhr_1m_pct", "hsi_ret_1m"]],
                on=["stock_code", "listing_date"])
    a = a[(a.board == "Main Board") & (a.listing_date >= "2009")]
    # Bloomberg's first day, as it was seen on the day; the prices in this panel are adjusted and for 28 listings since 2023 far
    # off. The one figure of Bloomberg's that is not usable (2177, 2021) is divided by a later consolidation.
    day_one = lambda k: (a[k] / 100).where(a.stock_code != "2177.HK")
    every = pd.DataFrame({"code": code(a.stock_code), "listed": pd.to_datetime(a.listing_date), "offer": a.offer_price_hkd,
                          "first": day_one("ir_open_pct").fillna(a.d1_open / a.offer_price_hkd - 1),
                          "last": day_one("ir_close_pct").fillna(a.d1_close / a.offer_price_hkd - 1), "month": a.bhr_1m,
                          "month2": a.after_bhr_1m_pct / 100, "hsi": a.hsi_ret_1m, "times": a.retail_sub_ratio_clean}).sort_values(["listed", "code"])
    t = pd.concat([table(n) for n in TIERS])
    t["code"] = code(t.code)
    t = t[(t.pool != "B") & (t.applied_shares == t.groupby("code").applied_shares.transform("min"))]
    t["got"], t["asked"] = t.expected_shares * t.applicants, t.applied_shares * t.applicants
    t = t.groupby("code").agg(lot=("applied_shares", "first"), got=("got", "sum"), asked=("asked", "sum"))
    odds = {c: (int(r.lot), r.got / r.asked) for c, r in t.iterrows()}
    todo = [c for c in pd.read_csv(io.BytesIO(get(TEXTS + "universe_hkex.csv"))).stock_code if c not in odds]
    with ThreadPoolExecutor(16) as pool:
        odds |= dict(zip(todo, pool.map(lambda c: one_lot(get(f"{TEXTS}text/allotment/{c:05d}.txt").decode()), todo)))
    late = [r for r in json.loads(get(NEWEST))["items"] if HSI_END < r["listing"] <= LISTED[1] and int(r["code"]) in odds]
    late = pd.DataFrame([{"code": int(r["code"]), "listed": pd.Timestamp(r["listing"]), "offer": r["issue"], "first": r["fo"] / 100,
                          "last": r["fc"] / 100} for r in late])
    x = pd.concat([every, late], ignore_index=True)
    x = x[(x.listed >= LISTED[0]) & x.code.isin(odds)].copy()
    x["lot"], x["odds"] = [odds[c][0] for c in x.code], [odds[c][1] for c in x.code]
    return every, x.sort_values(["listed", "code"])[["code", "listed", "offer", "lot", "odds", "first", "last"]].reset_index(drop=True)


def funding(get) -> pd.DataFrame:
    """Funding paid by the holders of Binance's perpetual futures: sum by UTC day and coin."""
    def listing(prefix: str, tag: str) -> list[str]:
        out, mark = [], ""
        while True:
            page = get(f"{earlier.BINANCE}?delimiter=/&prefix={prefix}&marker={mark}").decode()
            out += re.findall(tag, page)
            more = re.search(r"<NextMarker>([^<]+)</NextMarker>", page)
            if not more:
                return out
            mark = more.group(1)

    def rows(key: str) -> list[tuple]:
        z = zipfile.ZipFile(io.BytesIO(get(f"{earlier.BINANCE}/{key}")))
        lines = (v.split(",") for v in z.read(z.namelist()[0]).decode().splitlines())
        return [(key.split("/")[-2][:-4], int(v[0]), float(v[2])) for v in lines if v[0].isdigit()]
    root = "data/futures/um/monthly/fundingRate/"
    pairs = [p for p in listing(root, rf"<CommonPrefixes><Prefix>{root}([^/<]+)/</Prefix>") if p.isascii() and p.endswith("USDT")]
    with ThreadPoolExecutor(32) as pool:
        keys = [k for ks in pool.map(lambda p: listing(f"{root}{p}/", r"<Key>([^<]+\.zip)</Key>"), pairs) for k in ks]
        d = pd.DataFrame([r for rs in pool.map(rows, keys) for r in rs], columns=["coin", "ms", "rate"])
    d["day"] = pd.to_datetime(d.ms, unit="ms").dt.round("min").dt.normalize()
    return d.pivot_table(index="day", columns="coin", values="rate", aggfunc="sum").asfreq("D")


def twins(packed) -> pd.DataFrame:
    """Adjusted closes of the mainland shares of the companies in TWIN."""
    want, got = {f"features/{a}/close.day.bin": h + ".HK" for h, a in TWIN.items()}, {}
    with tarfile.open(fileobj=packed, mode="r:gz") as t:
        for m in t:
            name = m.name.split("/", 1)[-1]
            if name == "calendars/day.txt":
                days = pd.to_datetime(t.extractfile(m).read().decode().split())
            elif name in want:
                got[want[name]] = np.frombuffer(t.extractfile(m).read(), "<f4")
    return pd.DataFrame({h: pd.Series(b[1:], days[int(b[0]):int(b[0]) + len(b) - 1]) for h, b in got.items()}).reindex(days).astype(float)


def fetch() -> None:
    import requests
    from requests.adapters import HTTPAdapter, Retry
    web = requests.Session()
    web.mount("https://", HTTPAdapter(pool_maxsize=32, max_retries=Retry(5, backoff_factor=0.5, status_forcelist=(500, 502, 503, 504))))

    def get(url: str) -> bytes:
        r = web.get(url, timeout=900)
        r.raise_for_status()
        return r.content
    CACHE.mkdir(parents=True, exist_ok=True)
    every, x = new_listings(get)
    every.to_pickle(CACHE / "listings.pkl")
    x.to_pickle(CACHE / "one_lot.pkl")
    z, late = np.load(CACHE / "hk.npz"), pd.DataFrame(json.loads(get(HSI)))
    known, late = pd.Series(z["index"][:, 1], pd.to_datetime(z["days"])), late.set_index(pd.to_datetime(late.date)).close
    price = pd.concat([known, late[late.index > known.index[-1]]])
    (1 + price.pct_change().fillna(0) + hk.DIVIDEND / 252).cumprod().to_pickle(CACHE / "hsi.pkl")
    d = pd.read_csv(io.BytesIO(get(FED)))
    dates = set(d.date[d.type == "scheduled"]) | {"2020-03-18", "2026-12-09"}      # planned, then held three days early; the latest
    pd.Series(sorted(pd.to_datetime(list(dates)))).to_pickle(CACHE / "fed.pkl")
    funding(get).to_pickle(CACHE / "funding.pkl")
    twins(io.BytesIO(get(MAINLAND))).to_pickle(CACHE / "twins.pkl")
    print(len(every), "listings,", len(x), "with official odds,", len(dates), "Fed meetings")


# ---------------------------------------------------------------- N1 to N3: one lot of every new listing
def hk_days() -> pd.DatetimeIndex:
    """Trading days in Hong Kong: those of the price set, then the exchange's calendar."""
    known = pd.to_datetime(np.load(CACHE / "hk.npz")["days"])
    later = [d for d in pd.bdate_range(known[-1] + pd.Timedelta(days=1), "2026-12-24") if not market_days.is_holiday("hk", d.date())]
    return known.append(pd.DatetimeIndex(later))


def when(x: pd.DataFrame, days: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray]:
    """The session of each listing (the next one, if a typhoon closed the exchange) and the session of the application."""
    at = days.searchsorted(x.listed)
    return at, at - np.where(x.listed >= FINI, 4, 7)


def expected(x: pd.DataFrame, price: str = "first", fee: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """HK$ from one application for one lot: when the lot is allotted, and on average (its chance times that)."""
    paid = x.lot * x.offer
    sold = paid * (1 + x[price]) * (1 - LATE)
    won = (sold - paid * (1 + CHARGE) - [paper.fee("hk", "sell", int(n), float(v)) for n, v in zip(x.lot, sold)]).to_numpy(float)
    return won - fee, x.odds.to_numpy(float) * won - fee


def subscribe(x: pd.DataFrame, days: pd.DatetimeIndex, gain: np.ndarray, only: np.ndarray | None = None, pot: float = POT) -> dict:
    """The pot day by day. An application locks 1.2 times the price of the lot from four sessions before the listing (seven
    before December 2023) to two sessions after it; without the money free it is not made."""
    at, begin = when(x, days)
    need = (TOP * x.lot * x.offer * (1 + CHARGE)).to_numpy(float)
    took, locked = np.zeros(len(x), bool), []
    for i in np.lexsort((need, begin)):
        if only is not None and not only[i]:
            continue
        have = pot + gain[took & (at < begin[i])].sum()
        if need[i] <= have - sum(m for end, m in locked if end >= begin[i]):
            took[i] = True
            locked.append((at[i] + 2, need[i]))
    flow = np.zeros(len(days))
    np.add.at(flow, at[took], gain[took])
    return {"value": pd.Series(pot + flow.cumsum(), days), "took": took}


def warm(x: pd.DataFrame, every: pd.DataFrame, days: pd.DatetimeIndex, last: int = 10) -> np.ndarray:
    """N3: whether the last ten listings before the day of the application opened above their offer prices on average."""
    old = pd.concat([every[["code", "listed", "first"]], x[["code", "listed", "first"]]]).drop_duplicates(["code", "listed"])
    old = old.dropna().sort_values(["listed", "code"])
    apply_on = days[when(x, days)[1]]
    return np.array([old["first"][(old.listed < d).to_numpy()].iloc[-last:].mean() > 0 for d in apply_on])


def judge_pot(value: pd.Series, hsi: pd.Series, span: tuple[str, str]) -> dict:
    """Against the S&P 500 all the time, and against it and the Hang Seng Index for as long as that is known: the lower t."""
    v = value[span[0]:span[1]]
    fund = base.market()["fund"]
    line = lambda s, on: (lambda y: (y / y.iloc[0]).to_numpy())(s.reindex(s.index.union(on)).ffill().reindex(on))
    years = lambda on: (on[-1] - on[0]).days / 365.25
    r = base.verdict(line(v, v.index), {"S&P 500": line(fund, v.index)}, ["S&P 500"], 5, years(v.index))
    k = v[:min(pd.Timestamp(span[1]), hsi.index[-1])].index
    both = base.verdict(line(v, k), {"S&P 500": line(fund, k), "Hang Seng Index": line(hsi, k)}, ["S&P 500", "Hang Seng Index"], 5, years(k))
    return r | {"t_sp500": r["t"], "t_both": both["t"], "t": min(r["t"], both["t"])}


def family_n() -> dict:
    x, every, days = pd.read_pickle(CACHE / "one_lot.pkl"), pd.read_pickle(CACHE / "listings.pkl"), hk_days()
    hsi = pd.read_pickle(CACHE / "hsi.pkl")
    out, early = {}, (x.listed < "2025").to_numpy()
    for key, price, only in (("N1", "first", None), ("N2", "last", None), ("N3", "first", warm(x, every, days))):
        won, mean = expected(x, price)
        s = subscribe(x, days, mean, only)
        took, r = s["took"], judge_pot(s["value"], hsi, LISTED)
        each = lambda pick: round(float(mean[took & pick].mean()), 1)
        wanted = np.ones(len(x), bool) if only is None else only
        r |= {"applications": int(took.sum()), "no_money": int((wanted & ~took).sum()), "average_hkd": each(wanted),
              "average_hkd_2023_2024": each(early), "average_hkd_2025_2026": each(~early)}
        r["pass"] = bool(r["t"] >= PASS and r["money"] and min(r["average_hkd_2023_2024"], r["average_hkd_2025_2026"]) > 0)
        year = x.listed.dt.year.to_numpy()
        r["by_year"] = {int(y): {"listings": int((took & (year == y)).sum()), "lots_expected": round(float(x.odds[took & (year == y)].sum()), 1),
                                 "hkd": round(float(mean[took & (year == y)].sum()))} for y in np.unique(year)}
        r["since_august_2025_hkd_each"] = each((x.listed >= "2025-08-04").to_numpy())
        r["without_best_five_hkd_each"] = round(float(np.sort(mean[took])[:-5].mean()), 1)
        r["at_a_fee"], r["with_a_pot_of"] = {}, {}
        for f in (50, 100):
            v = subscribe(x, days, expected(x, price, f)[1], only)["value"]
            r["at_a_fee"][f] = round(float(v[LISTED[1]] - POT))
        for p in (10_000, 20_000):
            q = subscribe(x, days, mean, only, p)
            r["with_a_pot_of"][p] = {"applications": int(q["took"].sum()), "hkd": round(float(q["value"][LISTED[1]] - p))}
        draw = np.random.default_rng(1).random((10_000, int(took.sum()))) < x.odds.to_numpy()[took]
        luck = {y: (draw[:, year[took] == y] * won[took][year[took] == y]).sum(1) for y in np.unique(year)}
        r["luck_hkd"] = {int(y): [round(float(v)) for v in np.quantile(q, (0.05, 0.5, 0.95))] + [round(100 * float((q < 0).mean()))] for y, q in luck.items()}
        out[key] = r
    out["N1"]["2010_to_2022_with_estimated_odds"] = long_ago(every, x)
    return out


def long_ago(every: pd.DataFrame, x: pd.DataFrame) -> dict:
    """Not judged: N1 in 2010 to 2022 with a lot of HK$4,000 and the average odds that listings as much in demand had from
    2023 to July 2025. HK$ an application, by year."""
    edge = [0, 1.0001, 3, 7, 15, 50, 100, 300, 1000, np.inf]
    now = x.merge(every[["code", "listed", "times"]], on=["code", "listed"])
    now = now[(now.listed < "2025-08-04") & now.times.notna()]
    table = now.groupby(pd.cut(now.times, edge, labels=False)).odds.mean()
    old = every[(every.listed >= "2010") & (every.listed < "2023") & every.times.notna() & every["first"].notna()].copy()
    old["lot"], old["offer"], old["odds"] = 4000, 1.0, table.reindex(pd.cut(old.times, edge, labels=False)).to_numpy()
    mean = pd.Series(expected(old)[1], old.listed.dt.year.to_numpy())
    return {"listings": len(old), "average_hkd": round(float(mean.mean()), 1), "by_year": {int(y): round(float(v), 1) for y, v in mean.groupby(level=0).mean().items()}}


# ---------------------------------------------------------------- N4: a new share after its first day
def rule_n4(span: tuple[str, str], times: int = 1) -> dict:
    """Every calendar month counts once: the average trade of the listings of that month."""
    e = pd.read_pickle(CACHE / "listings.pkl")
    e = e[(e.listed >= span[0]) & (e.listed <= span[1]) & e.month.notna() & e.hsi.notna()]
    agree = (e.month - e.month2).abs() <= 0.2
    e, side = e[agree], hk.cost("stock", 3) * times
    net = (1 + e.month) * (1 - side) / (1 + side) - 1
    fund = base.market()["fund"]
    at = lambda d: fund.to_numpy()[fund.index.searchsorted(d, "right") - 1]
    spx = at(e.listed + pd.DateOffset(months=1)) / at(e.listed) - 1
    ahead = (net - e.hsi).groupby(e.listed.dt.to_period("M")).mean().to_numpy()
    return {"t": round(base.t_of(ahead, 1), 2), "trades": len(e), "left_out": int((~agree).sum()), "net_a_trade": round(100 * float(net.mean()), 2),
            "middle_trade": round(100 * float(net.median()), 2), "won": round(100 * float((net > 0).mean()), 1),
            "hang_seng": round(100 * float(e.hsi.mean()), 2), "S&P 500": round(100 * float(spx.mean()), 2), "money": bool(net.mean() > spx.mean())}


# ---------------------------------------------------------------- D1 and D2: a second helping of the S&P 500 on chosen days
def expiry_week(days: pd.DatetimeIndex) -> np.ndarray:
    """The week of the month's third Friday."""
    friday = days + pd.to_timedelta(4 - days.dayofweek, "D")
    return ((friday.day >= 15) & (friday.day <= 21)).astype(float)


def even_week(days: pd.DatetimeIndex, meetings: pd.Series) -> np.ndarray:
    """Weekdays -1 to 3, 9 to 13, 19 to 23 and 29 to 33, counted from the Fed's last scheduled announcement (0)."""
    met = meetings.to_numpy("datetime64[D]")
    d = days.to_numpy("datetime64[D]")
    k = np.searchsorted(np.busday_offset(met, -1), d, "right") - 1
    n = np.where(k >= 0, np.busday_count(met[np.maximum(k, 0)], d), 99)
    return (((n + 1) % 10 < 5) & (n <= 33)).astype(float)


def rule_d(key: str, span: tuple[str, str], times: int = 1) -> dict:
    m = base.market()
    on = expiry_week(m.index) if key == "D1" else even_week(m.index, pd.read_pickle(CACHE / "fed.pkl"))
    on = pd.Series(on, m.index)
    day = m["fund"].pct_change().fillna(0)
    both = day + on * (day - base.BORROW / 252) - on.diff().abs().fillna(0) * earlier.INDEX * times
    use = slice(*(pd.Timestamp(d) for d in span))
    path = lambda r: np.cumprod(np.append(1.0, 1 + r[use].to_numpy()))
    days = day[use].index
    r = base.verdict(path(both), {"S&P 500": path(day)}, ["S&P 500"], 5, (days[-1] - days[0]).days / 365.25)
    return r | {"share_of_days": round(100 * float(on[use].mean()), 1), "times": int((on[use].diff() == 1).sum())}


# ---------------------------------------------------------------- H1: Hong Kong shares behind their mainland twins
def behind(h: pd.DataFrame, a: pd.DataFrame) -> pd.DataFrame:
    """How far the mainland price stands above the Hong Kong price, less the average of that over 60 sessions."""
    a = a.reindex(h.index.union(a.index)).ffill(limit=5).reindex(h.index)
    gap = np.log(a / h[a.columns])
    return gap - gap.rolling(60, min_periods=60).mean()


def rule_h1(span: tuple[str, str], times: int = 1, n: int = 3, hold: int = 20) -> dict:
    b, a = hk.Book("stock", span), pd.read_pickle(CACHE / "twins.pkl")
    score = behind(b.close, a).reindex(columns=b.close.columns)
    can = b.can & score.notna()
    picks = base.leaders(score.to_numpy()[b.before], (can & (score > 0)).to_numpy()[b.before], b.grow, n)
    line, traded = base.pot(picks, b.grow, np.ones(len(b.grow), bool), n, hold, hk.cost("stock", n) * times)
    others = {k: b.others[k] for k in ("S&P 500", "Hang Seng Index")} | {"all pairs": base.average(can.to_numpy()[b.before], b.grow, 5)}
    r = base.verdict(line, others, ["Hang Seng Index", "all pairs"], 5, b.years)
    return r | {"pairs": round(float(can.to_numpy()[b.before].sum(1).mean()), 1), "traded_a_year": round(float(traded / b.years), 1)}


# ---------------------------------------------------------------- K1 and K2: what holders of crypto futures pay
def week_paid(paid: pd.DataFrame, names: list[str], days: pd.DatetimeIndex) -> pd.DataFrame:
    """Funding over the seven days up to and including each day, for coins at Binance spot (futures on 1,000 units count for
    the coin; a coin that came back after a break is `NAME#2`). Missing unless paid on all seven days."""
    known = {}
    for c in names:
        plain = c.split("#")[0]
        key = next((k for k in (plain, "1000" + plain, "1000000" + plain) if k in paid), None)
        if key:
            known[c] = paid[key]
    return pd.DataFrame(known).reindex(days).rolling(7, min_periods=7).sum().reindex(columns=names)


def rule_k1(span: tuple[str, str], times: int = 1) -> dict:
    t, days = base.coins(), pd.date_range(*span)
    names = [c for c in t["close"] if c not in ("BTC", "ETH")]
    o, c, usd = (t[k][names] for k in ("open", "close", "usd"))
    old = c.notna().rolling(earlier.HISTORY).sum() == earlier.HISTORY
    big = usd.rolling(30).median().where(old).rank(axis=1, ascending=False, method="first") <= earlier.SIZE
    score = -week_paid(pd.read_pickle(CACHE / "funding.pkl"), names, o.index).where(big).to_numpy()
    cost, price = earlier.COIN * times, o.to_numpy()
    act = earlier.spread(earlier.best(score, 5, 0.2, price), o.index.day_of_week == 0, cost)
    a, z = o.index.get_indexer([days[0], days[-1]])
    line, invested, traded = earlier.replay(range(a, z + 1), price, act, cost, c.ffill().shift().to_numpy())
    one = lambda s: s / s.iloc[0]
    fund = one(base.market()["fund"].reindex(days - pd.Timedelta(days=1), method="ffill").set_axis(days))
    others = {"Bitcoin": one(t["open"]["BTC"].reindex(days)), "S&P 500": fund, "all coins": earlier.coin_strategy("all", t, days, 0)[0]}
    r = base.verdict(line, {k: v.to_numpy() for k, v in others.items()}, ["Bitcoin", "all coins"], 7, (days[-1] - days[0]).days / 365.25)
    r["money"] = bool(line[-1] > max(others["Bitcoin"].iloc[-1], fund.iloc[-1]))
    return r | {"with_futures": round(float(np.isfinite(score[a - 1:z]).sum(1).mean()), 1), "traded_a_year": round(traded / ((z - a) / 365.25), 1)}


def rule_k2(span: tuple[str, str], times: int = 1) -> dict:
    """Half the pot in each coin while the last seven days of funding came to no more than 0.01% every eight hours, the rate
    the exchange charges when nobody is in a hurry."""
    t, days = base.coins(), pd.date_range(*span)
    paid = week_paid(pd.read_pickle(CACHE / "funding.pkl"), ["BTC", "ETH"], t["open"].index)
    lines, held, use = [], [], slice(days[0], days[-1])
    for c in ("BTC", "ETH"):
        price = t["open"][c]
        on = (paid[c].shift() <= 21 * 0.0001 + 1e-9).astype(float)               # known the evening before
        r = on.shift().fillna(0) * price.pct_change().fillna(0)                   # held since yesterday's open
        r = (1 + r) * (1 - on.diff().abs().fillna(0) * earlier.MAIN * times) - 1
        r = r[use].copy()
        r.iloc[0] = -on[days[0]] * earlier.MAIN * times
        lines.append((1 + r).cumprod())
        held.append(float(on[use].mean()))
    one = lambda s: s / s.iloc[0]
    fund = one(base.market()["fund"].reindex(days - pd.Timedelta(days=1), method="ffill").set_axis(days))
    others = {"Bitcoin": one(t["open"]["BTC"].reindex(days)), "Ether": one(t["open"]["ETH"].reindex(days)), "S&P 500": fund}
    line = (lines[0] + lines[1]) / 2
    r = base.verdict(line.to_numpy(), {k: v.to_numpy() for k, v in others.items()}, ["Bitcoin", "Ether"], 7, (days[-1] - days[0]).days / 365.25)
    half = (others["Bitcoin"] + others["Ether"]) / 2
    r["money"] = bool(line.iloc[-1] > max(half.iloc[-1], fund.iloc[-1]))
    return r | {"half_and_half": round(float(100 * half.iloc[-1] ** (365.25 / (days[-1] - days[0]).days) - 100), 1), "share_of_days": [round(100 * h) for h in held]}


# ---------------------------------------------------------------- run
RULE = {"N4": rule_n4, "D1": lambda s, k=1: rule_d("D1", s, k), "D2": lambda s, k=1: rule_d("D2", s, k), "H1": rule_h1, "K1": rule_k1, "K2": rule_k2}


def run(phase: str) -> dict:
    done = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    if phase in done:
        raise SystemExit(f"{phase}: already run")
    late = phase != "first"
    todo = [k for k in RULE if not late or phase == "second" and done["first"][k]["sits"]]
    r = {}
    for k in todo:
        r[k] = RULE[k](PERIOD[k][late]) | {"double_cost": {a: b for a, b in RULE[k](PERIOD[k][late], 2).items() if a in ("year", "net_a_trade")}}
        r[k]["pass" if late else "sits"] = bool(r[k]["t"] >= (PASS if late else GATE) and r[k]["money"])
    if late:
        r = family_n() | r
    for k, v in r.items():
        print(k, NAMES[k], json.dumps(v, ensure_ascii=False), flush=True)
    done[phase] = r
    OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    return done


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fetch":
        fetch()
    elif cmd in ("first", "second", "corrected"):
        run(cmd)
    else:
        raise SystemExit(__doc__)
