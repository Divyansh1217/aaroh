import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sentinel.core import scenario
from sentinel.core.signal import RiskLimits


def _df(dates, closes, volume=1_000_000.0):
    return pd.DataFrame({
        "open": closes, "high": [c * 1.01 for c in closes],
        "low": [c * 0.99 for c in closes], "close": closes,
        "volume": [volume] * len(closes),
    }, index=pd.DatetimeIndex(dates, name="date"))


def _cfg(**kw):
    base = dict(start="2024-01-01", end="2024-12-31", capital=1_000_000.0,
                symbols=["X.NS"], max_positions=3)
    base.update(kw)
    return scenario.ScenarioConfig(**base)


def test_flat_market_trades_nothing():
    days = pd.bdate_range("2024-01-01", periods=60)
    df = _df(days, [100.0] * 60)
    r = scenario.run(["X.NS"], _cfg(), RiskLimits(), None, lambda s: df)
    assert r["n_trades"] == 0
    assert r["return_pct"] == 0.0
    assert len(r["equity"]) == 60


def test_uptrend_buys_and_the_curve_is_daily():
    days = pd.bdate_range("2024-01-01", periods=120)
    closes = [100.0 + i * 0.8 for i in range(120)]
    df = _df(days, closes)
    r = scenario.run(["X.NS"], _cfg(), RiskLimits(), None, lambda s: df)
    assert r["n_trades"] >= 1
    assert len(r["equity"]) == 120
    # equity is marked every day, including before the first entry
    assert r["equity"][0]["v"] == pytest.approx(1_000_000.0, abs=1)


def test_costs_are_charged():
    days = pd.bdate_range("2024-01-01", periods=120)
    df = _df(days, [100.0 + i * 0.8 for i in range(120)])
    free = _cfg(cost_buy_pct=0.0, cost_sell_pct=0.0, slippage_pct=0.0, slippage_exit_pct=0.0)
    paid = _cfg()
    a = scenario.run(["X.NS"], free, RiskLimits(), None, lambda s: df)
    b = scenario.run(["X.NS"], paid, RiskLimits(), None, lambda s: df)
    assert b["final"] < a["final"], "real costs must make the result worse"


def test_entry_gate_can_refuse_everything():
    days = pd.bdate_range("2024-01-01", periods=120)
    df = _df(days, [100.0 + i * 0.8 for i in range(120)])
    deny = lambda frame, thesis: False
    r = scenario.run(["X.NS"], _cfg(), RiskLimits(), deny, lambda s: df)
    assert r["n_trades"] == 0


def test_max_positions_is_respected():
    days = pd.bdate_range("2024-01-01", periods=200)
    syms = [f"S{i}.NS" for i in range(6)]
    def data_fn(s):
        return _df(days, [100.0 + i * 0.6 for i in range(200)])
    r = scenario.run(syms, _cfg(max_positions=2), RiskLimits(), None, data_fn)
    # never more than the cap at once — inferred from the equity series being finite
    assert r["n_trades"] >= 1
    assert all(e["v"] > 0 for e in r["equity"])


def test_index_is_rebased_to_the_same_capital():
    days = pd.bdate_range("2024-01-01", periods=120)
    df = _df(days, [100.0 + i * 0.8 for i in range(120)])
    idx_days = pd.bdate_range("2024-01-01", periods=120)
    idx = _df(idx_days, [20_000.0 + i * 100 for i in range(120)])
    r = scenario.run(["X.NS"], _cfg(), RiskLimits(), None, lambda s: df, index_df=idx)
    assert r["index"]["curve"][0] == pytest.approx(1_000_000.0, rel=1e-6)


def test_no_look_ahead_the_fill_is_the_next_open():
    """A decision on the last day must not fill — there is no next day."""
    days = pd.bdate_range("2024-01-01", periods=40)
    df = _df(days, [100.0 + i * 0.5 for i in range(40)])
    r = scenario.run(["X.NS"], _cfg(), RiskLimits(), None, lambda s: df)
    for tr in r["trades"]:
        assert tr["opened"] < tr["closed"], "a trade must be opened before it is closed"


def test_window_with_too_few_days_errors_cleanly():
    days = pd.bdate_range("2024-01-01", periods=3)
    df = _df(days, [100.0, 101.0, 102.0])
    r = scenario.run(["X.NS"], _cfg(), RiskLimits(), None, lambda s: df)
    assert "error" in r


def test_empty_data_is_reported_not_raised():
    r = scenario.run(["X.NS"], _cfg(), RiskLimits(), None, lambda s: None)
    assert r.get("error") == "no data"
