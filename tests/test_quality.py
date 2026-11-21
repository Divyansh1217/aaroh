import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aaroh.core import quality, regime
from aaroh.models import QualityReport


def _df(n=120, close=None, volume=None):
    close = close if close is not None else [100.0 + i * 0.1 for i in range(n)]
    volume = volume if volume is not None else [1_000_000.0] * n
    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=n, freq="D")
    return pd.DataFrame(
        {"open": close, "high": close, "low": close, "close": close, "volume": volume},
        index=idx,
    )


def test_clean_series_passes():
    rep = quality.validate_series("X.NS", _df())
    assert rep.ok, [c for c in rep.failures]


def test_short_series_fails():
    rep = quality.validate_series("X.NS", _df(30))
    assert not rep.ok
    assert any(c.name == "rows" for c in rep.failures)


def test_nan_close_fails():
    df = _df()
    df.loc[df.index[5], "close"] = None
    rep = quality.validate_series("X.NS", df)
    assert not rep.ok
    assert any(c.name == "close_not_null" for c in rep.failures)


def test_nonpositive_close_fails():
    df = _df()
    df.loc[df.index[5], "close"] = 0.0
    rep = quality.validate_series("X.NS", df)
    assert not rep.ok
    assert any(c.name == "close_positive" for c in rep.failures)


def test_recent_zero_volume_fails_but_historical_is_tolerated():
    df = _df()
    df.loc[df.index[0], "volume"] = 0.0          # historical holiday
    assert quality.validate_series("X.NS", df).ok
    df.loc[df.index[-1], "volume"] = 0.0         # today, no trade
    rep = quality.validate_series("X.NS", df)
    assert not rep.ok
    assert any(c.name == "recent_volume_nonzero" for c in rep.failures)


def test_extreme_gap_fails():
    df = _df()
    df.loc[df.index[50], "close"] *= 1.5
    rep = quality.validate_series("X.NS", df)
    assert not rep.ok
    assert any(c.name == "no_extreme_gaps" for c in rep.failures)


def test_report_shape():
    rep = quality.validate_series("X.NS", _df())
    d = rep.as_dict()
    assert d["symbol"] == "X.NS" and d["ok"] is True and d["checks"]


def test_regime_classifies_trending():
    r = regime.classify({"price": 110, "sma20": 105, "sma50": 100, "sma200": 95,
                         "bb_upper": 112, "bb_lower": 98, "bb_mid": 105, "ann_vol_pct": 18})
    assert r.kind == "trending"
    assert r.tradeable


def test_regime_high_vol_is_not_tradeable():
    r = regime.classify({"price": 100, "ann_vol_pct": 75.0})
    assert r.kind == "high_vol"
    assert not r.tradeable


def test_regime_range():
    r = regime.classify({"price": 100, "sma20": 99, "sma50": 101, "sma200": None,
                         "bb_upper": 120, "bb_lower": 80, "bb_mid": 100, "ann_vol_pct": 22})
    assert r.kind == "range"


def test_regime_trusts_adx_over_bollinger_width():
    """A strong trend with wide bands is a trend, not a range.

    Regression: bandwidth is a volatility reading, and requiring a narrow band
    to call a trend labelled a volatile uptrend (ADX 52) as "range" — which made
    the gate refuse the whole watchlist for the wrong reason.
    """
    r = regime.classify({"price": 1200, "sma20": 1150, "sma50": 1100, "sma200": 1050,
                         "bb_upper": 1320, "bb_lower": 1080, "bb_mid": 1200,
                         "ann_vol_pct": 25, "adx": 52.0})
    assert r.kind == "trending"
    assert r.tradeable


def test_regime_low_adx_is_range_even_when_averages_align():
    """The mirror case: aligned averages but no trend behind them."""
    r = regime.classify({"price": 1200, "sma20": 1150, "sma50": 1100, "sma200": 1050,
                         "bb_upper": 1212, "bb_lower": 1188, "bb_mid": 1200,
                         "ann_vol_pct": 25, "adx": 12.0})
    assert r.kind == "range"
