"""加密貨幣倉: a virtual pot that holds Bitcoin and Ether only while each is above its 200-day average.

Pretend money: it places no orders and needs no account. The rule, the costs and the one look at the result
were written down before the first day that counts: research/PREREG_2026-12-27_crypto_pot.md. Nothing here
feeds the scores, the market condition, the candidate lists, the simulated account or 小倉.

data/crypto_prices.csv keeps the opening and closing price of each day. A day is added once Binance has
published it and never changes after that, so every run works the whole pot out again from that file and a
published result stays put. Days are UTC: one runs from 08:00 to 08:00 in Hong Kong.
"""
from __future__ import annotations

import csv
import io
import json
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

from .data import DATA, DOCS, now_hkt

PRICES, VIEW, SMALL_POT = DATA / "crypto_prices.csv", DOCS / "crypto_pot.json", DOCS / "paper_pot.json"
SOURCE = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision/data/spot"    # Binance's public data store
COINS = {"BTC": "比特幣", "ETH": "以太幣"}
FIRST = date(2025, 6, 1)         # of the prices kept: a year for the chart and 200 days before it
START = date(2026, 12, 28)
REVIEW = START + timedelta(days=365)
CAPITAL = 34_000.0
AVERAGE = 200
COST = 0.0015                    # of the value bought or sold
CHART = 365
RULES = (f"虛擬資金 {CAPITAL:,.0f} 港元,比特幣同以太幣各一半,由 {START} 朝早 8 點起計。每日朝早 8 點(UTC 零時)當收市:"
         f"收市價高過最近 {AVERAGE} 日平均價,嗰一半就即刻用新一日嘅開市價買齊;唔係就沽清做現金。兩隻各自計,唔會互相調錢。"
         f"每次買或者賣計 {COST:.2%} 成本(Binance 現貨手續費 0.10%,加 0.05% 滑價);現金冇利息,唔用槓桿,唔掂合約。"
         "價錢用 Binance 公開嘅每日數據,每日大約 10 至 11 點先有上一日嘅價,星期六日唔更新,所以呢頁會遲幾個鐘至兩日先見到買賣。"
         "規則 2026-12-27 已經寫低,之後唔改。")
PAST = ("同一規則用舊數據計:2018 年 3 月至 2026 年 12 月每年 +26.7%,最大跌幅 −61%(一直揸住兩隻:+14.4%,−80%);"
        "2022 年起每年 +18.3%,最大跌幅 −31%(一直揸住:−6.2%,−69%)。揀規則嗰陣已經睇過呢啲數據,所以唔算證實。"
        "以往一年大約買賣 13 次,最長試過連續 315 日全部係現金。")


# ---------------------------------------------------------------- prices
def _file(coin: str, kind: str, stamp: str) -> dict:
    """{day: (open, close)} from one of Binance's files; empty if it is not published (yet)."""
    import requests
    pair = f"{coin}USDT"
    res = requests.get(f"{SOURCE}/{kind}/klines/{pair}/1d/{pair}-1d-{stamp}.zip", timeout=20)
    if res.status_code == 404:
        return {}
    res.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(res.content)) as z:
        text = z.read(z.namelist()[0]).decode()
    out = {}
    for r in csv.reader(io.StringIO(text)):
        if r and r[0].isdigit():                      # some files start with a line of column names
            seconds = int(r[0][:10])                  # milliseconds up to 2024, microseconds since
            out[datetime.fromtimestamp(seconds, timezone.utc).date()] = (float(r[1]), float(r[4]))
    return out


def _published(days: list[date], file) -> dict:
    """{coin: {day: (open, close)}} for `days`: monthly files where a whole month is missing, daily ones otherwise."""
    got = {c: {} for c in COINS}
    months = [m for m, n in Counter(d.isoformat()[:7] for d in days).items() if n >= 28]
    with ThreadPoolExecutor(8) as pool:
        for kind, wanted in (("monthly", lambda c: months),
                             ("daily", lambda c: [d.isoformat() for d in days if d not in got[c]])):
            jobs = [(c, kind, stamp) for c in COINS for stamp in wanted(c)]
            for (c, *_), prices in zip(jobs, pool.map(lambda j: file(*j), jobs)):
                got[c].update(prices)
    return got


def load() -> list:
    """[(day, {coin: (open, close)})] as kept, oldest first."""
    if not PRICES.exists():
        return []
    with PRICES.open(encoding="utf-8", newline="") as f:
        return [(date.fromisoformat(r["day"]), {c: (float(r[f"{c}_open"]), float(r[f"{c}_close"])) for c in COINS})
                for r in csv.DictReader(f)]


def save(rows: list) -> None:
    lines = [["day", *(f"{c}_{k}" for c in COINS for k in ("open", "close"))]]
    lines += [[d.isoformat(), *(str(v) for c in COINS for v in px[c])] for d, px in rows]
    PRICES.write_text("\n".join(map(",".join, lines)) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- the pot
def replay(rows: list) -> dict:
    """Follow the rule through `rows`, which has no missing days."""
    half = CAPITAL / len(COINS)
    cash, units, held = dict.fromkeys(COINS, half), dict.fromkeys(COINS, 0.0), {}
    closes, gaps, average, above, since = {c: [] for c in COINS}, {c: [] for c in COINS}, {}, {}, {}
    trades, history, fees, never_sold = [], [], 0.0, {}
    for day, px in rows:
        if day >= START:                              # the close before decides, this day's open is the price
            for c in COINS:
                price = px[c][0]
                never_sold.setdefault(c, half * (1 - COST) / price)
                if above[c] and c not in held:
                    held[c] = {"coin": c, "opened": day.isoformat(), "entry": price, "spent": cash[c]}
                    fees += cash[c] * COST
                    units[c], cash[c] = cash[c] * (1 - COST) / price, 0.0
                elif c in held and not above[c]:
                    t = held.pop(c)
                    fees += units[c] * price * COST
                    cash[c], units[c] = units[c] * price * (1 - COST), 0.0
                    trades.append({"coin": c, "name": COINS[c], "opened": t["opened"], "closed": day.isoformat(),
                                   "entry": t["entry"], "exit": price, "pnl_hkd": round(cash[c] - t["spent"], 2),
                                   "pnl_pct": round(cash[c] / t["spent"] - 1, 4)})
        for c in COINS:
            close = px[c][1]
            closes[c].append(close)
            if len(closes[c]) >= AVERAGE:
                average[c] = sum(closes[c][-AVERAGE:]) / AVERAGE
                if above.get(c) != (close > average[c]):
                    above[c], since[c] = close > average[c], day.isoformat()
                gaps[c].append([day.isoformat(), round(100 * (close / average[c] - 1), 1)])
        if day >= START:
            history.append([day.isoformat(), round(sum(cash[c] + units[c] * px[c][1] for c in COINS), 2),
                            round(sum(never_sold[c] * px[c][1] for c in COINS), 2)])
    return {"cash": cash, "units": units, "held": held, "average": average, "above": above, "since": since,
            "gaps": gaps, "trades": trades, "history": history, "fees": fees}


def _voo() -> dict:
    """{session: what the same money would be worth in VOO}: 小倉 started on the same day with the same money."""
    pot = json.loads(SMALL_POT.read_text(encoding="utf-8")) if SMALL_POT.exists() else {}
    same = pot.get("start") == START.isoformat() and pot.get("capital") == CAPITAL
    return {d: v for d, _, v in pot["history"]} if same else {}


def view(rows: list, voo: dict) -> dict:
    s, (last, px) = replay(rows), rows[-1]
    coins = []
    for c, name in COINS.items():
        close, avg, h = px[c][1], s["average"][c], s["held"].get(c)
        worth = s["cash"][c] + s["units"][c] * close
        coins.append({"coin": c, "name": name, "close": close, "average": round(avg, 2), "gap": round(close / avg - 1, 4),
                      "above": s["above"][c], "since": s["since"][c], "held": bool(h), "value_hkd": round(worth, 2),
                      "opened": h and h["opened"], "entry": h and h["entry"],
                      "pnl_hkd": h and round(worth - h["spent"], 2), "pnl_pct": h and round(worth / h["spent"] - 1, 4)})
    history = [[*r, next((voo[d] for d in sorted(voo, reverse=True) if d <= r[0]), None)] for r in s["history"]]
    _, equity, hold, in_voo = history[-1] if history else (None, CAPITAL, CAPITAL, None)
    look = next((r for r in history if r[0] == (REVIEW - timedelta(days=1)).isoformat() and r[3] is not None), None)
    return {"asof": last.isoformat(), "start": START.isoformat(), "review": REVIEW.isoformat(), "capital": CAPITAL,
            "rules": RULES, "past": PAST, "equity": equity, "ret": round(equity / CAPITAL - 1, 4),
            "hold_ret": round(hold / CAPITAL - 1, 4), "voo_ret": in_voo and round(in_voo / CAPITAL - 1, 4),
            "cash": round(sum(s["cash"].values()), 2), "fees": round(s["fees"], 2), "coins": coins,
            "trades": s["trades"][::-1], "history": history,
            "result": look and {"pot": look[1], "voo": look[3], "passed": look[1] > look[3]},
            "gaps": [[d, g, e] for (d, g), (_, e) in list(zip(*s["gaps"].values()))[-CHART:]]}


def update(now: datetime | None = None, file=_file) -> bool:
    """Take in the days Binance has published since the last run. True if the page's file changed."""
    now = now or now_hkt()
    rows = load()
    day = rows[-1][0] + timedelta(days=1) if rows else FIRST
    today = now.astimezone(timezone.utc).date()       # still running, so not a day yet
    days = [day + timedelta(days=i) for i in range((today - day).days)]
    got = _published(days, file)
    for d in days:
        px = {c: got[c].get(d) for c in COINS}
        if None in px.values():                       # never skip a day: the average counts all of them
            break
        if rows and not all(0.9 < px[c][0] / rows[-1][1][c][1] < 1.1 for c in COINS):
            raise ValueError(f"{d}: the opening price does not follow from the close before it")
        rows.append((d, px))
    if len(rows) < AVERAGE:
        raise RuntimeError(f"only {len(rows)} days of prices")
    old = json.loads(VIEW.read_text(encoding="utf-8")) if VIEW.exists() else {}
    new = view(rows, _voo())
    new = {"updated": old["updated"] if old.get("asof") == new["asof"] else now.strftime("%Y-%m-%d %H:%M"), **new}
    if new == old:
        return False
    save(rows)
    VIEW.write_text(json.dumps(new, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"  crypto pot: {new['asof']} HK${new['equity']:,.0f}, " +
          ", ".join(f"{c['coin']} {c['gap']:+.1%} {'held' if c['held'] else 'cash'}" for c in new["coins"]))
    return True
