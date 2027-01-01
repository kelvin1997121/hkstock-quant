"""Price data from Yahoo Finance (works from Hong Kong and from GitHub's servers).

HK prices on Yahoo are delayed about 15 minutes. A run during trading hours sees
today's bar so far; the report marks that as 盤中.
"""
from __future__ import annotations

import os
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from . import market_days
from .universe import Market

HKT = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DOCS = ROOT / "docs"


@dataclass
class Prices:
    close: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    volume: pd.DataFrame
    observed: pd.DataFrame | None = None
    benchmark_recovery: dict | None = None
    open: pd.DataFrame | None = None      # only for entries in hkstock/measure.py; never filled in

    def valid_bars(self) -> pd.DataFrame:
        """Price/volume presence before imputation, for signal and outcome eligibility."""
        return self.observed if self.observed is not None else self.observed_bars()

    def signal_eligible(self) -> pd.DataFrame:
        """Date-specific minimum history for equity scores, without changing the loader gate.

        The loader's full-window >60-Close filter is a data-availability check,
        not proof that 61 real trading observations were known on an earlier date.
        Count only observed, complete price/volume rows on or before each date.
        The stored raw observation mask prevents forward fills or half-day
        continuity-only prices from becoming genuine observations.
        """
        observed = self.valid_bars() & self.high.ge(self.close) & self.close.ge(self.low)
        return observed & observed.cumsum().gt(60)

    def tradable(self) -> pd.Series:
        """Latest row has an observed, positive OHLC and traded volume for a stock."""
        return self.valid_bars().iloc[-1]

    def completed_through(self, day, session: str) -> Prices:
        """Remove the unfinished current session (and any future-dated feed rows)."""
        dates = self.close.index.date
        keep = dates <= day if session == "收市後" else dates < day
        obs = self.valid_bars().loc[keep]
        return Prices(*(getattr(self, name).loc[keep] for name in ("close", "high", "low", "volume")), obs,
                      open=None if self.open is None else self.open.loc[keep])

    def priced_bars(self) -> pd.DataFrame:
        """Complete, positive, finite price range with close inside that range."""
        good = lambda f: f.gt(0) & f.lt(float("inf"))
        return (good(self.close) & good(self.high) & good(self.low)
                & self.high.ge(self.close) & self.close.ge(self.low))

    def observed_bars(self) -> pd.DataFrame:
        # Do this BEFORE forward-filling prices so absent/partial bars do not become eligible.
        return self.priced_bars() & self.volume.gt(0) & self.volume.lt(float("inf"))

    @property
    def turnover(self) -> pd.DataFrame:
        return self.close * self.volume


def _download(tickers: list[str], period: str, *, serial_once: bool = False, **window) -> pd.DataFrame:
    import yfinance as yf
    # a private tz cache avoids yfinance's "database is locked" when threads share one
    yf.set_tz_cache_location(tempfile.mkdtemp(prefix="yf_"))
    last = None
    for attempt in range(1 if window or serial_once else 3):
        try:
            df = yf.download(tickers, **(window or {'period': period}), auto_adjust=True, progress=False,
                             threads=not serial_once, group_by="column")
            if not df.empty:
                return df
        except Exception as e:  # network hiccup: wait and retry
            last = e
        if not window and not serial_once:
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"Yahoo download failed: {last}")


def _retry_missing_equities(raw: pd.DataFrame, equities: list[str], benchmark: str,
                            period: str) -> pd.DataFrame:
    """Retry only an isolated full-history omission, never latest-only/partial bars."""
    expected = list(dict.fromkeys(equities))
    fields = ("Close", "High", "Low", "Volume")
    if not isinstance(raw.columns, pd.MultiIndex) or raw.columns.nlevels != 2 or not raw.columns.is_unique:
        print("::warning::Yahoo bulk result has invalid OHLCV column identity; no per-ticker retry")
        return raw
    close = raw["Close"].reindex(columns=expected) if "Close" in raw.columns.get_level_values(0) else pd.DataFrame(index=raw.index, columns=expected, dtype=float)
    healthy = (close.gt(0) & close.lt(float("inf"))).sum().gt(60)
    minimum = (4 * len(expected) + 4) // 5
    if int(healthy.sum()) < minimum:
        print(f"::warning::Yahoo declared equity history coverage {int(healthy.sum())}/{len(expected)} below {minimum}; no per-ticker retry; existing continuity/quality checks remain")
        return raw
    missing = [t for t in expected if close[t].isna().all()]
    if not missing:
        return raw
    print(f"::warning::Yahoo missing complete history: {', '.join(missing)}")
    if len(missing) > 3:
        print(f"::warning::Yahoo {len(missing)} missing histories exceed serial retry cap 3; no per-ticker attempts")
        return raw
    if ("Close", benchmark) not in raw.columns:
        return raw
    ref_close = raw[("Close", benchmark)]
    ref_ok = ref_close.gt(0) & ref_close.lt(float("inf"))
    base_dates = pd.DatetimeIndex(raw.index).tz_localize(None)
    if not ref_ok.any() or not base_dates.is_unique or base_dates.hasnans or not base_dates.equals(base_dates.normalize()):
        print("::warning::Yahoo missing trusted bulk date grid/benchmark; no per-ticker attempts")
        return raw
    latest = base_dates[ref_ok.to_numpy()].max()
    for ticker in missing:
        current_cols = raw.columns[raw.columns.get_level_values(1) == ticker]
        # A partially populated row needs its own source-specific investigation; never mix feeds.
        if len(current_cols) and raw.loc[:, current_cols].notna().any().any():
            print(f"::warning::Yahoo missing Close for {ticker} but other fields exist; no overwrite")
            continue
        try:
            addition = _download([ticker], period, serial_once=True)
            if (not isinstance(addition.columns, pd.MultiIndex) or addition.columns.nlevels != 2
                    or not addition.columns.is_unique or set(addition.columns.get_level_values(1)) != {ticker}
                    or not all((f, ticker) in addition.columns for f in fields)):
                raise ValueError("wrong or incomplete retry column identity")
            dates = pd.DatetimeIndex(addition.index).tz_localize(None)
            if (not dates.is_unique or dates.hasnans or not dates.equals(dates.normalize())
                    or not dates.isin(base_dates).all()):
                raise ValueError("retry dates outside original bulk session grid or duplicate")
            c, h, l, v = (addition[(f, ticker)] for f in fields)
            present = pd.concat([c, h, l, v], axis=1).notna()
            good_prices = (c.gt(0) & c.lt(float("inf")) & h.gt(0) & h.lt(float("inf"))
                           & l.gt(0) & l.lt(float("inf")) & h.ge(c) & c.ge(l))
            valid_row = good_prices & v.ge(0) & v.lt(float("inf"))
            observed = valid_row & v.gt(0)
            if (present.any(axis=1) & ~valid_row).any():
                raise ValueError("invalid or partial adjusted OHLCV retry rows")
            if int(observed.sum()) <= 60 or latest not in dates[observed.to_numpy()]:
                raise ValueError("insufficient actual history or missing benchmark-day traded bar")
            # Add the entire independently sourced ticker, aligned to existing dates only.
            addition = addition.copy()
            addition.index = dates
            addition = addition.reindex(base_dates)
            addition.index = raw.index
            addition.columns.names = raw.columns.names
            raw = pd.concat([raw.drop(columns=current_cols), addition], axis=1)
            print(f"  Yahoo serial retry recovered {ticker}: {int(observed.sum())} actual adjusted bars")
        except Exception as exc:
            print(f"::warning::Yahoo serial retry did not recover {ticker}: {exc}")
    return raw


def _split(df: pd.DataFrame, tickers: list[str]) -> Prices:
    def field(name):
        out = df[name] if name in df.columns.get_level_values(0) else pd.DataFrame(index=df.index)
        return out.reindex(columns=tickers)
    close = field("Close")
    keep = [t for t in close.columns if close[t].notna().sum() > 60]
    missing = sorted(set(tickers) - set(keep))
    if missing:
        print(f"  skipped (missing or <=60 nonmissing Yahoo Close observations): {', '.join(missing)}")
    p = Prices(close[keep], field("High")[keep], field("Low")[keep], field("Volume")[keep])
    p.close.index = pd.to_datetime(p.close.index).tz_localize(None)
    for f in (p.high, p.low, p.volume):
        f.index = p.close.index
    return p


# Exact previously published, after-close observations, cross-checked against independent
# reports. These are not model estimates; never apply to another day, current session,
# or a date with no genuine equity panel. Preserve source precision and audit trail.
ARCHIVED_BENCHMARK_CLOSES = {
    ("^HSI", "2026-12-22"): (22230.6797, "https://github.com/kelvin1997121/hkstock-quant/blob/b7e362a0700926ab4e42b12de580119e05076da6/docs/data.json"),
    ("^GSPC", "2026-12-22"): (7318.0698, "https://github.com/kelvin1997121/hkstock-quant/blob/6a042cce206e8054af65ff270dbfa4d238221763/docs/us.json"),
}


def _opens(raw: pd.DataFrame, prices: Prices) -> pd.DataFrame | None:
    """Opening prices on the grid of `prices`. An open that is missing, or outside its own day's range,
    stays empty: it is never filled in, so a trade that would need it is left out."""
    if "Open" not in raw.columns.get_level_values(0):
        return None
    o = raw["Open"].copy()
    o.index = pd.to_datetime(o.index).tz_localize(None)
    o = o[~o.index.duplicated(keep="last")].reindex(index=prices.close.index, columns=prices.close.columns)
    o = o.apply(pd.to_numeric, errors="coerce")
    slack = prices.close.abs() * 1e-6               # adjusted prices carry rounding noise
    return o.where(o.gt(0) & o.le(prices.high + slack) & o.ge(prices.low - slack))


def expected_gaps(index, market: str) -> list[pd.Timestamp]:
    """Missing interior exchange days within the maintained calendar (2026 onward)."""
    if len(index) < 2:
        return []
    present = set(index.normalize())
    start = max(index.min().normalize(), pd.Timestamp("2026-01-01"))
    end = index.max().normalize()
    return [d for d in pd.bdate_range(start, end)
            if d not in present and not market_days.is_holiday(market, d.date())]


def recover_benchmark(prices: Prices, m: Market, period: str) -> dict:
    """Try only historical gaps, using real bars; never synthesize missing equity sessions."""
    close = prices.close
    if m.index not in close:
        raise RuntimeError(f'{m.key} primary benchmark {m.index} unavailable; refusing analysis')
    valid = close[m.index].gt(0) & close[m.index].lt(float("inf"))
    days = expected_gaps(close.index[valid], m.key)
    recovered = {}
    if len(days) > 5:
        raise RuntimeError(f"{m.key} benchmark history has {len(days)} missing sessions; refusing mass repair")
    equities = [t for t in m.names() if t in close]
    minimum = max(1, int(len(m.names()) * .8 + .999999))
    refetch_used = False
    for day in days:
        # If the provider omitted the entire date, retry the actual stock panel too.
        mask = prices.observed_bars()[equities]
        have = int(mask.loc[day].sum()) if day in mask.index else 0
        pinned = ARCHIVED_BENCHMARK_CLOSES.get((m.index, day.date().isoformat()))
        if pinned is not None and have >= minimum:
            # Both independent and exact-date refetches were checked when this archival
            # close was pinned. Avoid repeating the failed network request each run.
            value, source = pinned
            prices.close.at[day, m.index] = value
            recovered[day.date().isoformat()] = {"close": value, "source": source,
                                                 "actual_equity_bars": have}
            continue
        if have < minimum:
            raise RuntimeError(f'{m.key} missing session {day.date()}: genuine stock bars {have}/{minimum}; not fabricating history; await next normal bulk refresh')
        if refetch_used:
            raise RuntimeError(f'{m.key} multiple unresolved benchmark gaps; limited to one exact-date refetch per normal run')
        refetch_used = True
        tickers = [m.index]
        try:
            raw = _download(tickers, period, start=day.date().isoformat(),
                            end=(day + pd.Timedelta(days=1)).date().isoformat())
            for name in ("close", "high", "low", "volume"):
                frame = getattr(prices, name)
                addition = raw[name.title()].copy()
                addition.index = pd.to_datetime(addition.index).tz_localize(None)
                if day not in addition.index:
                    continue
                if day not in frame.index:
                    frame = frame.reindex(frame.index.union(pd.DatetimeIndex([day]))).sort_index()
                for ticker in addition.columns.intersection(frame.columns):
                    if pd.isna(frame.at[day, ticker]) and pd.notna(addition.at[day, ticker]):
                        frame.at[day, ticker] = addition.at[day, ticker]
                setattr(prices, name, frame)
            union = prices.close.index
            for name in ("high", "low", "volume"):
                union = union.union(getattr(prices, name).index)
            for name in ("close", "high", "low", "volume"):
                setattr(prices, name, getattr(prices, name).reindex(union).sort_index())
        except Exception as exc:
            print(f"::warning::{m.key} exact date refetch {day.date()} failed: {exc}")
        # Require a real trading panel; an archived benchmark alone doesn't supply equities.
        mask = prices.observed_bars()[equities]
        have = int(mask.loc[day].sum()) if day in mask.index else 0
        if have < minimum:
            raise RuntimeError(f"{m.key} missing session {day.date()}: genuine stock bars {have}/{minimum}; not fabricating history")
        candidate = prices.close.at[day, m.index]
        source = "Yahoo exact-date historical refetch"
        if not (pd.notna(candidate) and 0 < candidate < float("inf")):
            pinned = ARCHIVED_BENCHMARK_CLOSES.get((m.index, day.date().isoformat()))
            if pinned is None:
                raise RuntimeError(f"{m.key} missing benchmark close {day.date()}; no verified source")
            candidate, source = pinned
            prices.close.at[day, m.index] = candidate
        recovered[day.date().isoformat()] = {"close": float(candidate), "source": source,
                                             "actual_equity_bars": have}
    return recovered


def _half_day_price_only(prices: Prices, m: Market, equities: list[str]) -> pd.DataFrame:
    """Real HK half-day prices without volume: continuity, not a traded bar."""
    priced = prices.priced_bars()[equities]
    if m.key != "hk":
        return priced & False
    volume = prices.volume[equities]
    half = pd.Series([market_days.is_early_close("hk", d.date()) for d in priced.index], priced.index)
    return (priced & (volume.isna() | volume.eq(0))).mul(half, axis=0)


def _quarantine_equity_rows(prices: Prices, m: Market, observed: pd.DataFrame) -> Prices:
    """Remove malformed/partial equity values before the established limited fill.

    Keep coherent price-only, no-positive-volume rows for the existing stale
    display and historical price handling, but never mark them observed.
    Keep the raw observation mask separately. Only declared equities change,
    never benchmarks or non-equity context/extra series.
    """
    equities = [t for t in m.names() if t in prices.close]
    if not equities:
        return prices
    traded = observed[equities]
    vol = prices.volume[equities]
    no_positive_volume = vol.isna() | vol.eq(0)
    price_only = prices.priced_bars()[equities] & no_positive_volume
    any_price = prices.close[equities].notna() | prices.high[equities].notna() | prices.low[equities].notna()
    malformed = ~traded & ~price_only & ~(~any_price & no_positive_volume)
    if malformed.any().any():
        print(f"::warning::{m.key} quarantined {int(malformed.sum().sum())} malformed/partial equity bars")
    frames = []
    for name in ("close", "high", "low", "volume"):
        frame = getattr(prices, name).copy()
        keep = traded if name == "volume" else traded | price_only
        frame[equities] = frame[equities].where(keep)
        frames.append(frame)
    return Prices(*frames)


def validate_interior_equity_sessions(prices: Prices, m: Market) -> None:
    """Reject broad missing equity panels even where the benchmark is intact.

    Only check maintained-calendar interior sessions with meaningful local
    coverage. A ticker is expected only if it has genuine bars on BOTH sides
    within 20 benchmark sessions; this avoids pre-listing, delisted and long
    suspended constituents. A few individual missing stocks are tolerated.
    """
    equities = [t for t in m.names() if t in prices.close]
    if not equities:
        return
    observed = prices.observed_bars()[equities]
    previous = observed.shift(1).rolling(20, min_periods=1).max().fillna(0).astype(bool)
    following = observed.iloc[::-1].shift(1).rolling(20, min_periods=1).max().fillna(0).astype(bool).iloc[::-1]
    expected = previous & following
    cohort = expected.sum(axis=1)
    # Yahoo has a close but no volume for Hong Kong stocks on half days (all eleven from 2020 to February 2026, one of them
    # for half the stocks), and no later refresh adds it. On those listed days alone a real price counts as present. The bar itself stays unobserved
    # for signals and outcomes, and a half day without prices is refused like any other.
    present = observed | _half_day_price_only(prices, m, equities)
    have = (expected & present).sum(axis=1)
    meaningful = max(10, (len(m.names()) + 1) // 2)
    minimum = (4 * cohort + 4) // 5  # ceil(80% of locally observed constituents)
    for day in cohort.index[(cohort >= meaningful) & (have < minimum)]:
        if (pd.Timestamp("2026-01-01") <= day.normalize()
                and day.date() <= market_days.COVERED_UNTIL
                and not market_days.is_holiday(m.key, day.date())):
            raise RuntimeError(
                f"{m.key} interior equity session {day.date()}: genuine stock bars "
                f"{have.at[day]}/{minimum.at[day]} required of {cohort.at[day]} locally observed; "
                "not fabricating history; await next normal bulk refresh")


def load(m: Market, period: str = "5y") -> tuple[Prices, pd.DataFrame]:
    """Returns (stock + benchmark prices, context closes)."""
    tickers = list(m.names()) + list(m.extras) + list(m.flow_etfs) + list(m.benchmarks)
    raw = _retry_missing_equities(_download(tickers, period), list(m.names()), m.index, period)
    prices = _split(raw, tickers)
    recovery = recover_benchmark(prices, m, period)
    # Drop non-trading days only after resolving known historical benchmark gaps.
    rows = prices.close[m.index].gt(0) & prices.close[m.index].lt(float('inf'))
    prices = Prices(*(getattr(prices, f)[rows] for f in ("close", "high", "low", "volume")))
    validate_interior_equity_sessions(prices, m)
    # a stock with no bar on a trading day (suspended, or Yahoo late with today's bar) keeps its last
    # price for up to 5 days instead of dropping out with no price; volume for those days is 0
    observed = prices.observed_bars()
    prices = _quarantine_equity_rows(prices, m, observed)
    # Keep benchmark high/low missing rather than inventing them for archived close-only repairs.
    high, low = prices.high.ffill(limit=5), prices.low.ffill(limit=5)
    high[m.index], low[m.index] = prices.high[m.index], prices.low[m.index]
    prices = Prices(prices.close.ffill(limit=5), high, low, prices.volume.fillna(0), observed, recovery)
    prices.open = _opens(raw, prices)
    try:
        g = _download(list(m.context), period)["Close"]
        g.index = pd.to_datetime(g.index).tz_localize(None)
    except Exception as e:
        print(f"  context data failed: {e}")
        g = pd.DataFrame()
    return prices, g


def now_hkt() -> datetime:
    return datetime.now(HKT)


def local_now(m: Market) -> datetime:
    return datetime.now(ZoneInfo(m.tz))


def market_session(m: Market, ts: datetime | None = None) -> str:
    ts = (ts or now_hkt()).astimezone(ZoneInfo(m.tz))
    if ts.weekday() >= 5 or market_days.is_holiday(m.key, ts.date()):
        return "休市"
    hm = ts.hour * 100 + ts.minute
    if hm < 930:
        return "開市前"
    early = market_days.is_early_close(m.key, ts.date())
    if hm < market_days.analysis_end_hm(m.key, early):
        return "盤中"
    return "收市後"


def is_active(m: Market, ts: datetime | None = None) -> bool:
    """Weekday, between 08:00 and 18:30 exchange time: worth a scheduled run."""
    ts = (ts or now_hkt()).astimezone(ZoneInfo(m.tz))
    return (ts.weekday() < 5 and not market_days.is_holiday(m.key, ts.date())
            and 800 <= ts.hour * 100 + ts.minute <= 1830)


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")
