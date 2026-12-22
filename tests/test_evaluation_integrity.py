"""Regression checks for temporal correctness, no hindsight replacement, and coverage."""
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from hkstock import backtest, data, levels, tracking
from tests.test_core import synthetic_prices


def test_intraday_prices_are_never_complete_evaluation_outcomes():
    p = synthetic_prices(n_days=40)
    final = p.close.index[-1].date()
    partial = p.completed_through(final, "盤中")
    assert len(partial.close) == len(p.close) - 1
    assert partial.close.index[-1] == p.close.index[-2]
    assert len(partial.valid_bars()) == len(partial.close)
    assert len(p.completed_through(final, "收市後").close) == len(p.close)
    # Pre-open normal, even with a feed row erroneously stamped with the current date
    assert p.completed_through(final, "開市前").close.index[-1] == p.close.index[-2]


def test_ic_never_replaces_original_pick_with_future_survivor():
    idx = pd.date_range("2026-01-01", periods=13)
    cols = [f"S{i:02}" for i in range(21)]
    scores = pd.DataFrame([np.arange(21)] * len(idx), index=idx, columns=cols, dtype=float)
    # Vary the IC by day to obtain a finite t-stat.
    ret = pd.DataFrame([np.roll(np.arange(21) / 100, i % 3) for i in range(len(idx))],
                       index=idx, columns=cols)
    ret.loc[idx[0], cols[-1]] = np.nan  # top-ranked stock has no outcome
    ret.loc[idx[-1], cols[0]] = np.nan  # incomplete benchmark basket
    out = backtest._ic_test(scores, ret, step=1)
    assert out["n"] == 11 and out["missing_dates"] == 2
    assert out["start"] == str(idx[1].date()) and out["end"] == str(idx[-2].date())
    expected = (ret.loc[idx[1:-1], cols[-10:]].mean(axis=1) - ret.loc[idx[1:-1]].mean(axis=1)).mean() * 100
    assert out["top_excess"] == pytest.approx(expected, abs=0.01)


def test_ic_with_constant_scores_is_not_reported_as_valid():
    idx = pd.date_range("2026-01-01", periods=12)
    cols = [str(i) for i in range(21)]
    score = pd.DataFrame(1.0, index=idx, columns=cols)
    ret = pd.DataFrame([np.arange(21)] * 12, index=idx, columns=cols)
    result = backtest._ic_test(score, ret, step=1)
    assert result["n"] == 0 and result["undefined_dates"] == 12
    assert result["t"] is None and result["start"] is None


def test_backward_return_mask_does_not_credit_forward_filled_outcome():
    names = tuple(f"S{i:02}" for i in range(22)) + ("^IDX",)
    p = synthetic_prices(n_days=130, tickers=names)
    score = pd.DataFrame([np.arange(22)] * len(p.close), index=p.close.index, columns=names[:-1], dtype=float)
    p.observed = p.observed_bars()
    p.observed.loc[p.close.index[5], names[-2]] = False  # invalid endpoint of first signal
    out = backtest.run(p, score, score, pd.Series(0., index=p.close.index), "^IDX")
    assert out["short"]["missing_dates"] >= 1
    assert out["short"]["end"] <= p.close.index[-6].date().isoformat()


def test_short_plan_missing_intermediate_bar_is_not_counted_as_no_hit():
    names = tuple(f"S{i:02}" for i in range(22)) + ("^IDX",)
    p = synthetic_prices(n_days=80, tickers=names)
    score = pd.DataFrame([np.arange(22)] * len(p.close), index=p.close.index, columns=names[:-1], dtype=float)
    # Generous stops/targets ensure historical paths remain open on the following day.
    L = {"stop": p.close * 0.5, "t1": p.close * 2}
    p.observed = p.observed_bars()
    p.observed.loc[p.close.index[1], names[-2]] = False
    out = levels.test_short_plan(p, score, L)
    assert out["missing_trades"] == 1
    assert out["missing_dates"] == 1
    assert out["n"] == 130  # preserve a day's selected basket rather than score only survivors


def test_immature_and_missing_live_picks_do_not_score_false_losses(tmp_path, monkeypatch):
    p = synthetic_prices(n_days=35)
    d = p.close.index[5].date().isoformat()
    pending = p.close.index[-5].date().isoformat()
    p.observed = p.observed_bars()
    p.observed.loc[p.close.index[10], "AAA"] = False
    log = {day: {"regime_score": 20, "label": "偏好", "short": ["AAA", "BBB"], "long": [],
                 "universe": ["AAA", "BBB", "CCC"]} for day in (d, pending)}
    (tmp_path / "signals_log_us.json").write_text(json.dumps(log))
    monkeypatch.setattr(tracking, "DATA", tmp_path)
    r = tracking.evaluate(p, ["AAA", "BBB", "CCC"], "^IDX", "_us")
    assert r["n"] == 1 and r["pending"] == 1 and r["pick_n"] == 0 and r["missing_picks"] == 1
    assert r["short_hit"] is None and r["short_excess"] is None and r["series"][0]["excess"] is None
    assert isinstance(r["series"][0]["regime_ok"], bool)


def test_late_retroactive_claude_call_is_excluded_not_relabelled(tmp_path, monkeypatch):
    # Real example from the historical HK log: Nov 6 call first published on Nov 10.
    p = synthetic_prices(n_days=20)
    dates = pd.bdate_range("2026-11-02", periods=20)
    for f in (p.close, p.high, p.low, p.volume):
        f.index = dates
    (tmp_path / "claude_log.json").write_text(json.dumps({"hk": {
        "2026-11-06": {"call": "偏升", "picks": ["AAA"], "logged": "2026-11-10 08:34"},
        "2026-11-09": {"call": "偏跌", "picks": ["AAA"], "logged": "2026-11-10 08:30",
                       "universe": ["AAA", "BBB", "CCC"]},
    }}))
    monkeypatch.setattr(tracking, "DATA", tmp_path)
    r = tracking.evaluate_claude(p, ["AAA", "BBB", "CCC"], "^IDX", "hk")
    assert r["late"] == 1 and r["n"] == 1 and r["pick_n"] == 1
    assert [x["date"] for x in r["series"]] == ["2026-11-09"]


def test_us_holiday_and_dst_timestamp_gates():
    # Thanksgiving and weekend do not falsely exclude a pre-open publication.
    assert not tracking._is_late("2026-11-25", "2026-11-27 22:29", "us")
    assert tracking._is_late("2026-11-25", "2026-11-27 22:30", "us")
    # Summer US open at 21:30 HKT.
    assert not tracking._is_late("2026-07-06", "2026-07-07 21:29", "us")
    assert tracking._is_late("2026-07-06", "2026-07-07 21:30", "us")


def test_new_record_freezes_universe_and_timestamp(tmp_path, monkeypatch):
    monkeypatch.setattr(tracking, "DATA", tmp_path)
    tracking.record("2026-12-24", {"score": 20, "label": "偏好"}, ["AAA"], [], "_us",
                    universe=["BBB", "AAA", "AAA"], logged_at="2026-12-25 02:05")
    tracking.record("2026-12-24", {"score": -20, "label": "偏淡"}, ["CCC"], [], "_us",
                    universe=["CCC"], logged_at="2026-12-26 02:05")
    day = tracking.load("_us")["2026-12-24"]
    assert day["universe"] == ["AAA", "BBB"] and day["logged"] == "2026-12-25 02:05"
    assert day["short"] == ["AAA"]


def test_frozen_universe_cannot_silently_be_replaced_by_current_universe(tmp_path, monkeypatch):
    p = synthetic_prices(n_days=30)
    d = p.close.index[5].date().isoformat()
    (tmp_path / "signals_log.json").write_text(json.dumps({d: {
        "regime_score": 20, "label": "偏好", "short": ["AAA"], "long": [],
        "universe": ["AAA", "BBB", "REMOVED"],
    }}))
    monkeypatch.setattr(tracking, "DATA", tmp_path)
    res = tracking.evaluate(p, ["AAA", "BBB", "CCC"], "^IDX")
    assert res["n"] == 1 and res["pick_n"] == 0
    assert res["missing_picks"] == 1



def test_rounded_display_tstat_does_not_override_registered_threshold(monkeypatch):
    names = tuple(f"S{i:02}" for i in range(22)) + ("^IDX",)
    p = synthetic_prices(n_days=100, tickers=names)
    score = pd.DataFrame([np.arange(22)] * len(p.close), index=p.close.index, columns=names[:-1], dtype=float)
    monkeypatch.setattr(backtest, "_ic_test", lambda *a, **kw:
                        {"n": 20, "t": 1.996, "top_excess": 1.0})
    out = backtest.run(p, score, score, pd.Series(0., index=p.close.index), "^IDX")
    assert out["short"]["t"] == 2.0 and out["long"]["t"] == 2.0
    assert not out["short"]["pass"] and not out["long"]["pass"]
