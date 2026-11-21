"""Scoring, thesis construction and revision tests (no network)."""
import numpy as np
import pandas as pd
import pytest

from aaroh.core import signal
from aaroh.core.signal import Revision, RiskLimits, Thesis


def _frame(n=250, drift=0.001, vol=0.012, seed=0):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(drift, vol, n)))
    high = close * (1 + np.abs(rng.normal(0, vol / 2, n)))
    low = close * (1 - np.abs(rng.normal(0, vol / 2, n)))
    open_ = close * (1 + rng.normal(0, vol / 3, n))
    volume = rng.integers(1000, 10000, n).astype(float)
    idx = pd.date_range("2023-01-01", periods=n, freq="D")
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume},
        index=idx,
    )


def test_thesis_contract():
    t = signal.build_thesis("TEST.NS", _frame(), RiskLimits())
    assert t.direction in ("BUY", "SELL", "NEUTRAL")
    assert -5.0 <= t.composite <= 5.0
    assert 0.0 <= t.confidence <= 100.0
    assert t.indicators["price"] == pytest.approx(t.price)


def test_buy_has_risk_defined_levels():
    df = _frame(n=250, drift=0.002, vol=0.008, seed=3)
    t = signal.build_thesis("TEST.NS", df, RiskLimits())
    if t.direction == "BUY":
        assert t.entry and t.stop and t.target and t.qty
        assert t.stop < t.entry < t.target
        assert t.risk_rupees > 0
        # size never exceeds the max position cap
        assert t.qty * t.entry <= RiskLimits().capital * RiskLimits().max_position_pct / 100 + 1e-6
    else:
        assert t.entry is None


def test_neutral_has_no_levels():
    df = _frame(n=250, drift=0.0, vol=0.005, seed=7)
    t = signal.build_thesis("TEST.NS", df, RiskLimits())
    assert t.direction in ("BUY", "SELL", "NEUTRAL")
    if t.direction == "NEUTRAL":
        assert t.entry is None and t.stop is None and t.target is None


def test_composite_is_clamped():
    df = _frame(n=250, drift=0.01, vol=0.002, seed=1)
    t = signal.build_thesis("TEST.NS", df, RiskLimits())
    assert -5.0 <= t.composite <= 5.0


def test_score_rewards_priced_in_risk():
    """A calibrated thesis must outscore an overconfident one."""
    bold = Thesis(
        symbol="X", price=100, direction="BUY", confidence=80, composite=4.0,
        reasons=["a", "b", "c"], contrarian=[], indicators={"ann_vol_pct": 30},
    )
    tempered = Thesis(
        symbol="X", price=100, direction="BUY", confidence=60, composite=3.0,
        reasons=["a", "b", "c"], contrarian=["r1", "r2"], indicators={"ann_vol_pct": 30},
    )
    assert signal.decision_score(tempered) > signal.decision_score(bold)


def test_apply_revision_respects_direction_and_clamps():
    t = Thesis(
        symbol="X", price=100, direction="BUY", confidence=80, composite=4.0,
        reasons=["a"], contrarian=[], indicators={"price": 100, "atr14": 2.0},
    )
    rev = Revision(direction="NEUTRAL", composite_delta=-10.0, rationale="risk")
    out = signal.apply_revision(t, rev, RiskLimits())
    assert out.direction == "NEUTRAL"
    assert out.composite == -5.0
    assert out.entry is None


def test_apply_revision_drops_and_adds_points():
    t = Thesis(
        symbol="X", price=100, direction="BUY", confidence=80, composite=4.0,
        reasons=["a"], contrarian=["old bear"], indicators={"price": 100, "atr14": 2.0},
    )
    rev = Revision(
        composite_delta=-0.5,
        add_reasons=["new bull"],
        add_contrarian=["new bear"],
        drop_contrarian=["old bear"],
    )
    out = signal.apply_revision(t, rev, RiskLimits())
    assert "new bull" in out.reasons
    assert "new bear" in out.contrarian
    assert "old bear" not in out.contrarian
    assert out.composite == pytest.approx(3.5)


def test_position_never_exceeds_the_cap():
    """Sizing must floor to whole shares; rounding up breaches max_position_pct.

    Regression: round(295.5) -> 296 shares on an 846 rupee name is 25.04% of a
    1,000,000 book, over the 25% limit the size was computed against.
    """
    import pandas as pd
    from aaroh.core import signal

    # A steady uptrend: price 846, ATR small enough that the risk-based size
    # wants more shares than the cap allows.
    n = 260
    px = [100 + i * 0.5 for i in range(n)]
    df = pd.DataFrame({
        "open": px, "high": [p * 1.01 for p in px], "low": [p * 0.99 for p in px],
        "close": px, "volume": [1_000_000] * n,
    })
    limits = RiskLimits(capital=1_000_000, risk_per_trade_pct=1.0,
                        max_position_pct=25.0, atr_stop_mult=1.5, reward_risk=2.0)
    t = signal.build_thesis("X.NS", df, limits)
    assert t.qty == int(t.qty), "shares must be whole"
    assert t.qty * t.entry <= limits.capital * limits.max_position_pct / 100 + 1e-6, (
        f"{t.qty} shares at {t.entry} is over the {limits.max_position_pct}% cap"
    )
