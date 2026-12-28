"""Runs the coin half (G) of research/PREREG_2026-12-28d_github.md exactly. Do not change definitions here without a new
pre-registration. The strategies are those of github.com/freqtrade/freqtrade-strategies, run unchanged by the bot itself
(pip install freqtrade ta, in an environment of its own: `bot` below); fetching and judging need this repository's.

  python -m research.test_short_strategies fetch    # daily coin prices and the S&P 500, if not there yet
  git clone https://github.com/freqtrade/freqtrade-strategies research/cache/strategies
  git -C research/cache/strategies checkout 0e5ccccd543c2b1311b6efe829f419237cb5a26f
  python -m research.github_coins fetch first       # five-minute bars of the first period
  bot/bin/python research/github_coins.py run first
  python -m research.github_coins judge first
  ... and the same three with `second`, once, for those that passed the first
"""
from __future__ import annotations

import io
import json
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
CACHE, OUT = HERE / "cache" / "bot", HERE / "results_2026-12-28d.json"
STRATEGIES = HERE / "cache" / "strategies" / "user_data" / "strategies"
PERIOD = {"first": ("2024-01-01", "2025-06-30"), "second": ("2025-07-01", "2026-11-30")}
COINS, SLOTS, POT = 20, 3, 4350                          # coins to choose from, places, US$
COST, FEE = 0.002, 0.001                                 # one side: fee and slippage; the exchange's fee alone, for information
WARM = 6                                                 # months of prices before a period
FRAMES = ("5m", "15m", "30m", "1h", "4h", "12h", "1d")
OUTSIDE = {"lookahead_bias": "偷睇未來(作者自己標明)", "futures": "要沽空或者借錢"}
LEFT_OUT = {"DoesNothingStrategy": "冇買入規則", "BreakEven": "冇買入規則", "CustomStoplossWithPSAR": "示範檔", "InformativeSample": "示範檔",
            "TechnicalExampleStrategy": "示範檔", "Freqtrade_backtest_validation_freqtrade1": "示範檔", "FixedRiskRewardLoss": "示範檔",
            "multi_tf": "作者寫明唔好用嚟真買賣", "AlmgrenChrissStrategy": "2026 年先出", "TWAPStrategy": "2026 年先出", "TrendRiderStrategy": "2026 年先出",
            "BinHV45": "一分鐘一轉", "CCIStrategy": "一分鐘一轉", "Low_BB": "一分鐘一轉", "ReinforcedSmoothScalp": "一分鐘一轉",
            "Scalp": "一分鐘一轉", "SmoothScalp": "一分鐘一轉"}


def names() -> list[str]:
    """Every strategy in the repository that is not left out."""
    return sorted(f.stem for f in STRATEGIES.rglob("*.py") if f.parent.name not in OUTSIDE and f.stem not in LEFT_OUT)


def places(phase: str) -> list[str]:
    """The most traded coins of the month before the period."""
    from research import test_short_strategies as earlier
    t = earlier.coin_tables(pd.read_pickle(earlier.CACHE / "coins.pkl"))
    old = t["close"].notna().rolling(earlier.HISTORY).sum() == earlier.HISTORY
    day = pd.Timestamp(PERIOD[phase][0]) - pd.Timedelta(days=1)
    return list(t["usd"].rolling(30).median().where(old).loc[day].nlargest(COINS).index)


# ---------------------------------------------------------------- data
def fetch(phase: str) -> None:
    import requests
    from requests.adapters import HTTPAdapter, Retry
    from research.test_short_strategies import BINANCE
    web = requests.Session()
    web.mount("https://", HTTPAdapter(pool_maxsize=16, max_retries=Retry(5, backoff_factor=0.5, status_forcelist=(500, 502, 503, 504))))
    start, end = (pd.Timestamp(d) for d in PERIOD[phase])
    months = pd.period_range(start - pd.DateOffset(months=WARM), end, freq="M")
    folder = CACHE / phase / "binance"
    folder.mkdir(parents=True, exist_ok=True)

    def month(pair: str, m: pd.Period) -> np.ndarray | None:
        r = web.get(f"{BINANCE}/data/spot/monthly/klines/{pair}/5m/{pair}-5m-{m}.zip", timeout=60)
        if r.status_code == 404:                         # before its first month or after its last one
            return None
        r.raise_for_status()
        z = zipfile.ZipFile(io.BytesIO(r.content))
        a = pd.read_csv(z.open(z.namelist()[0]), header=None, usecols=range(6), dtype=str)
        a = a[a[0].str.isdigit()].astype(float).to_numpy()
        a[:, 0] = np.where(a[:, 0] > 1e14, a[:, 0] // 1000, a[:, 0])        # microseconds since 2025
        return a

    def pair(coins: tuple[str, str]) -> str:
        got = [a for a in (month("".join(coins), m) for m in months) if a is not None]
        a = np.vstack(got)
        d = pd.DataFrame(a[:, 1:], columns=["open", "high", "low", "close", "volume"],
                         index=pd.to_datetime(a[:, 0], unit="ms", utc=True).rename("date").as_unit("ms"))
        d = d[~d.index.duplicated()].sort_index()
        for f in FRAMES:
            x = d if f == "5m" else d.resample(f.replace("m", "min")).agg(
                {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
            x.reset_index().to_feather(folder / f"{coins[0]}_{coins[1]}-{f}.feather")
        gaps = int((d.index.to_series().diff().dt.total_seconds() > 300).sum())
        return f"{'/'.join(coins)} {d.index[0].date()} to {d.index[-1].date()}, {len(d)} bars, {gaps} gaps"

    chosen = places(phase)
    (folder.parent / "coins.json").write_text(json.dumps(chosen))
    with ThreadPoolExecutor(8) as pool:
        for line in pool.map(pair, [(c, "USDT") for c in chosen] + [("ETH", "BTC")]):
            print(line, flush=True)


# ---------------------------------------------------------------- the bot
def market(coin: str, money: str) -> dict:
    """What the bot asks the exchange about a pair. Its own answer cannot be reached from here."""
    span = lambda low, high: {"min": low, "max": high}
    return {"id": coin + money, "symbol": f"{coin}/{money}", "base": coin, "quote": money, "baseId": coin, "quoteId": money,
            "settle": None, "type": "spot", "spot": True, "margin": False, "swap": False, "future": False, "option": False,
            "active": True, "contract": False, "linear": None, "inverse": None, "taker": 0.001, "maker": 0.001,
            "contractSize": None, "expiry": None, "strike": None, "precision": {"amount": 1e-8, "price": 1e-8},
            "limits": {"amount": span(1e-8, 1e14), "price": span(1e-8, 1e9), "cost": span(5.0, 1e12), "leverage": span(None, None)},
            "info": {}}


def play(job: tuple[str, str, tuple[str, str], float]) -> str:
    """One strategy over one period by the bot's own backtest; its orders go to a file."""
    import logging
    import math
    import os
    import time
    import warnings
    warnings.filterwarnings("ignore")
    np.lib.math = math                                   # one file still asks numpy for it, as one could before numpy 2
    import ta.utils                                      # two files drop bars with gaps, but would now drop good ones for gaps in the
    whole = ta.utils.dropna                              # columns the bot keeps for itself: they shall look at the prices only
    ta.utils.dropna = lambda d: d.loc[whole(d[["date", "open", "high", "low", "close", "volume"]]).index]
    name, folder, (start, end), cost = job
    place, began = Path(folder), time.time()
    coins = json.loads((place / "coins.json").read_text())
    from freqtrade.commands import Arguments
    from freqtrade.commands.optimize_commands import setup_optimize_configuration
    from freqtrade.enums import RunMode
    from freqtrade.exchange import exchange
    from freqtrade.optimize.backtesting import Backtesting
    known = [market(c, "USDT") for c in coins] + [market("ETH", "BTC")]
    exchange.Exchange._load_async_markets = lambda self, reload=False: self._api_async.set_markets(known)
    config = {"stake_currency": "USDT", "stake_amount": "unlimited", "dry_run_wallet": POT, "tradable_balance_ratio": 0.99,
              "max_open_trades": SLOTS, "fee": cost, "dry_run": True, "dataformat_ohlcv": "feather",
              "exchange": {"name": "binance", "pair_whitelist": [c + "/USDT" for c in coins], "pair_blacklist": []},
              "pairlists": [{"method": "StaticPairList"}],
              "entry_pricing": {"price_side": "same", "use_order_book": False},
              "exit_pricing": {"price_side": "same", "use_order_book": False}}
    out = place / f"cost{1e4 * cost:g}"
    home = out / "home" / name
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.json").write_text(json.dumps(config))
    file = next(STRATEGIES.rglob(name + ".py"))
    span = f"{pd.Timestamp(start):%Y%m%d}-{pd.Timestamp(end) + pd.Timedelta(days=1):%Y%m%d}"
    logging.disable(logging.WARNING)
    sys.stdout = open(os.devnull, "w")
    try:
        args = Arguments(["backtesting", "--config", str(home / "config.json"), "--userdir", str(home), "--datadir", str(place / "binance"),
                          "--strategy-path", str(file.parent), "--strategy", name, "--timerange", span, "--export", "none",
                          "--cache", "none"]).get_parsed_arg()
        b = Backtesting(setup_optimize_configuration(args, RunMode.BACKTEST))
        data, when = b.load_bt_data()
        b.backtest_one_strategy(b.strategylist[0], data, when)
        trades = b.all_bt_content[b.strategylist[0].get_strategy_name()]["results"]
    except Exception as e:
        (out / f"{name}.json").write_text(json.dumps({"failed": f"{type(e).__name__}: {e}"[:600]}))
        return f"{name}: FAILED {type(e).__name__}: {str(e)[:200]}"
    finally:
        sys.stdout = sys.__stdout__
    rows = [[t["pair"].split("/")[0], o["ft_order_side"], int(o["order_filled_timestamp"]), float(o["amount"]), float(o["safe_price"]),
             str(t["exit_reason"])] for t in trades.to_dict("records") for o in t["orders"]]
    each = trades["profit_ratio"] if len(trades) else pd.Series([0.0])
    (out / f"{name}.json").write_text(json.dumps({
        "frame": b.timeframe, "trades": len(trades), "made": float(trades["profit_abs"].sum()) if len(trades) else 0.0,
        "won": round(100 * float((each > 0).mean())), "a_trade": round(100 * float(each.mean()), 2), "orders": rows}))
    return f"{name}: {len(trades)} trades, {time.time() - began:.0f} s"


def run(only: list[str], folder: Path, span: tuple[str, str], cost: float = COST, workers: int = 4) -> None:
    with ProcessPoolExecutor(workers, max_tasks_per_child=1) as pool:
        for line in pool.map(play, [(n, str(folder), span, cost) for n in only]):
            print(line, flush=True)


# ---------------------------------------------------------------- the verdict
def value(orders: list, price: pd.DataFrame, cost: float) -> np.ndarray:
    """What the pot is worth at the end of every day (UTC), from the bot's own orders; 1 the evening before the first."""
    if not orders:
        return np.ones(len(price) + 1)
    o = pd.DataFrame(orders, columns=["coin", "side", "time", "amount", "price", "why"])
    day = price.index.get_indexer(pd.to_datetime(o.time, unit="ms").dt.normalize())
    assert (day >= 0).all() and set(o.side) <= {"buy", "sell"}
    sign, money = np.where(o.side == "buy", 1.0, -1.0), (o.amount * o.price).to_numpy()
    cash = np.bincount(day, -sign * money - cost * money, len(price)).cumsum()
    worth = np.zeros(len(price))
    for c in o.coin.unique():
        mine = (o.coin == c).to_numpy()
        worth += np.bincount(day[mine], (sign * o.amount.to_numpy())[mine], len(price)).cumsum() * price[c].to_numpy()
    return np.append(1.0, 1 + (cash + worth) / POT)


def chosen(phase: str) -> list[str]:
    """All of them for the first period; for the second those that passed the first."""
    if phase == "first":
        return names()
    return [k for k, r in json.loads(OUT.read_text(encoding="utf-8"))["first"]["G"]["each"].items() if r.get("sits")]


def judge(phase: str, folder: Path | None = None) -> dict:
    from research import train_system as base
    folder = folder or CACHE / phase
    days = pd.date_range(*PERIOD[phase])
    before = days.union([days[0] - pd.Timedelta(days=1)])
    close = {c: pd.read_feather(folder / "binance" / f"{c}_USDT-1d.feather").set_index("date").close.tz_localize(None).reindex(before)
             for c in json.loads((folder / "coins.json").read_text())}
    price = pd.DataFrame(close)
    grow = (price / price.shift()).to_numpy()[1:]
    fund = base.market()["fund"].reindex(before, method="ffill").to_numpy()
    others = {"Bitcoin": (price["BTC"] / price["BTC"].iloc[0]).to_numpy(), "all coins": base.average(price.notna().to_numpy()[:-1], grow, 7),
              "S&P 500": fund / fund[0]}
    years, last = len(days) / 365.25, price.ffill().loc[days]
    verdict = lambda line: base.verdict(line, others, base.MARKETS["coin"], 7, years)
    got, lines = {}, {}
    for n in chosen(phase):
        r, cheap = (json.loads((folder / f"cost{1e4 * c:g}" / f"{n}.json").read_text()) for c in (COST, FEE))
        if "failed" in r:
            got[n] = {"failed": r["failed"]}
            continue
        lines[n] = value(r["orders"], last, COST)
        assert abs(lines[n][-1] - 1 - r["made"] / POT) < 0.002, f"{n}: my account and the bot's differ"
        got[n] = {"frame": r["frame"]} | verdict(lines[n]) | {k: r[k] for k in ("trades", "won", "a_trade")}
        v = verdict(value(cheap["orders"], last, FEE))
        got[n] |= {"fee_only": v["year"], "fee_only_t": v["t"], "sits" if phase == "first" else "pass":
                   bool(got[n]["t"] >= (base.GATE if phase == "first" else base.PASS) and got[n]["money"])}
    ran = [r for r in got.values() if "failed" not in r]
    total = lambda y: (1 + y / 100) ** years
    summary = {"ran": len(ran), "made_money": sum(r["year"] > 0 for r in ran), "ahead_of_bitcoin": sum(r["year"] > r["beat"]["Bitcoin"] for r in ran),
               "ahead_of_everything": sum(r["money"] for r in ran), "middle_year": float(np.median([r["year"] for r in ran])),
               "made_money_fee_only": sum(r["fee_only"] > 0 for r in ran), "ahead_of_bitcoin_fee_only": sum(r["fee_only"] > r["beat"]["Bitcoin"] for r in ran),
               "middle_total": round(100 * (total(np.median([r["year"] for r in ran])) - 1), 1),
               "all_together": verdict(np.mean(list(lines.values()), axis=0)), "coins": list(price.columns)}
    return {"each": got, "summary": summary}


if __name__ == "__main__":
    what, phase = sys.argv[1:3]
    done = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    if what == "fetch":
        fetch(phase)
    elif what == "run":
        for c in (COST, FEE):
            run(chosen(phase), CACHE / phase, PERIOD[phase], c)
    else:
        assert phase == "first" or "G" not in done.get("second", {}), "the second period is opened once"
        done.setdefault(phase, {})["G"] = judge(phase)
        OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        for k, r in sorted(done[phase]["G"]["each"].items(), key=lambda a: -a[1].get("year", -999)):
            print(f"{k:28s}", r)
        print(done[phase]["G"]["summary"])
