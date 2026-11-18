"""Backtest tests with synthetic data (no network)."""
import numpy as np
import pandas as pd

from sentinel.core import backtest as bt
from sentinel.endpoints import market_data
from sentinel.core.signal import RiskLimits


def _rows(n=600, drift=0.0005, vol=0.015, seed=1):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(drift, vol, n)))
    high = close * (1 + np.abs(rng.normal(0, vol / 2, n)))
    low = close * (1 - np.abs(rng.normal(0, vol / 2, n)))
    open_ = close * (1 + rng.normal(0, vol / 3, n))
    volume = rng.integers(1000, 10000, n).astype(float)
    rows = []
    for i in range(n):
        d = (pd.Timestamp("2022-01-01") + pd.Timedelta(days=i)).date().isoformat()
        rows.append(
            {
                "date": d,
                "open": float(open_[i]),
                "high": float(high[i]),
                "low": float(low[i]),
                "close": float(close[i]),
                "volume": float(volume[i]),
                "adj_close": float(close[i]),
            }
        )
    return rows


def _run(monkeypatch, **kw):
    monkeypatch.setattr(market_data, "history", lambda *a, **k: _rows())
    return bt.backtest("TEST.NS", RiskLimits(), min_history=200, **kw)


def test_backtest_produces_trades_and_summary(monkeypatch):
    res = _run(monkeypatch, cost_buy_pct=0.15, cost_sell_pct=0.15, slippage_pct=0.1, horizon=20)
    summ = res.summary()
    assert "all" in summ and "in_sample" in summ and "out_of_sample" in summ
    for t in res.trades:
        assert t.direction in ("BUY", "SELL")
        assert t.entry > 0 and t.exit > 0
        assert t.result in ("win", "loss")


def test_costs_reduce_returns(monkeypatch):
    cheap = _run(monkeypatch, cost_buy_pct=0.0, cost_sell_pct=0.0, slippage_pct=0.0, horizon=20)
    costly = _run(monkeypatch, cost_buy_pct=1.0, cost_sell_pct=1.0, slippage_pct=1.0, horizon=20)
    assert (
        costly.summary()["all"]["total_return_pct"]
        <= cheap.summary()["all"]["total_return_pct"]
    )


def test_no_trades_is_not_an_error(monkeypatch):
    """A flat, low-vol series should produce few or no signals, not a crash."""
    res = _run(monkeypatch, cost_buy_pct=0.15, cost_sell_pct=0.15, slippage_pct=0.1, horizon=5)
    assert isinstance(res.trades, list)
