"""Indicator tests on synthetic series (no network)."""
import numpy as np
import pandas as pd
import pytest

from sentinel.core import indicators as ind


def _s(vals):
    return pd.Series(vals, dtype=float)


def test_sma_value_and_warmup():
    s = _s([1, 2, 3, 4, 5])
    assert np.isnan(ind.sma(s, 3).iloc[1])
    assert ind.sma(s, 3).iloc[-1] == pytest.approx(4.0)


def test_ema_is_smooth_and_ordered():
    s = _s(np.linspace(10, 30, 50))
    e = ind.ema(s, 12).dropna()
    assert e.iloc[-1] > e.iloc[0]
    assert e.is_monotonic_increasing


def test_rsi_stays_in_bounds():
    s = _s(50 + np.sin(np.linspace(0, 12, 300)) * 10)
    r = ind.rsi(s, 14).dropna()
    assert ((r >= 0) & (r <= 100)).all()


def test_rsi_detects_uptrend():
    s = _s(np.linspace(10, 50, 120))
    assert ind.rsi(s, 14).iloc[-1] > 70


def test_macd_histogram_sign():
    s = _s(np.linspace(10, 30, 120))
    line, sig, hist = ind.macd(s)
    assert len(line) == len(sig) == len(hist) == len(s)
    assert hist.iloc[-1] > 0


def test_atr_positive_and_scales_with_range():
    df = pd.DataFrame({"high": [11.0, 12, 12], "low": [9.0, 10, 10], "close": [10.0, 11, 10.5]})
    assert (ind.atr(df, 2).dropna() > 0).all()
    wide = pd.DataFrame({"high": [20.0, 22, 22], "low": [9.0, 10, 10], "close": [10.0, 11, 10.5]})
    assert ind.atr(wide, 2).iloc[-1] > ind.atr(df, 2).iloc[-1]


def test_bollinger_bands_bracket_price():
    rng = np.random.default_rng(0)
    s = _s(100 + np.cumsum(rng.normal(0, 1, 80)))
    mid, up, lo = ind.bollinger(s)
    v = mid.dropna()
    assert (up.dropna() >= v).all()
    assert (lo.dropna() <= v).all()


def test_max_drawdown_and_vol():
    s = _s([100, 110, 90, 95, 80])
    assert ind.max_drawdown(s) == pytest.approx(-0.2727272, rel=1e-4)
    assert ind.annualized_vol(s) >= 0
