"""Reasoning-layer tests: rule-based agents and the iteration loop."""
import numpy as np
import pandas as pd
import pytest

from sentinel.core import signal
from sentinel.service.agents import RuleBasedAgents
from sentinel.service.loop import run_loop
from sentinel.core.signal import RiskLimits, Thesis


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


def _thesis(**kw):
    t = signal.build_thesis("TEST.NS", _frame(**kw), RiskLimits())
    return t


def test_contrarian_does_not_repeat_priced_in_points():
    t = _thesis(drift=0.01, vol=0.002, seed=1)
    agents = RuleBasedAgents()
    first = agents.contrarian(t)
    assert first.points, "expected at least one new challenge"

    # price the challenge in, then challenge again
    verifications = agents.verifier(t, first)
    rev = agents.revise(t, first, verifications, agents.risk(t, RiskLimits()))
    revised = signal.apply_revision(t, rev, RiskLimits())

    second = agents.contrarian(revised)
    for p in first.points:
        assert p not in second.points


def test_verifier_confirms_real_overbought_condition():
    t = _thesis(drift=0.01, vol=0.002, seed=1)
    agents = RuleBasedAgents()
    challenge = agents.contrarian(t)
    if not challenge.points:
        pytest.skip("no challenge generated for this series")
    verifications = agents.verifier(t, challenge)
    assert verifications
    assert all(v.status in ("verified", "refuted", "unverifiable") for v in verifications)


def test_risk_rejects_extreme_volatility():
    t = _thesis()
    t.indicators["ann_vol_pct"] = 200.0
    agents = RuleBasedAgents()
    assessment = agents.risk(t, RiskLimits(max_ann_vol_pct=80.0))
    assert assessment.verdict == "reject"


def test_risk_reduces_when_reward_is_poor():
    t = _thesis()
    t.direction = "BUY"
    t.entry, t.stop, t.target = 100.0, 99.0, 101.2  # risk 1, reward 1.2 -> R/R 1.2
    agents = RuleBasedAgents()
    assessment = agents.risk(t, RiskLimits())
    assert assessment.risk_reward == pytest.approx(1.2)
    assert assessment.verdict == "reduce"


def test_revision_is_idempotent_after_pricing_in():
    t = _thesis()
    agents = RuleBasedAgents()
    challenge = agents.contrarian(t)
    verifications = agents.verifier(t, challenge)
    risk = agents.risk(t, RiskLimits())
    first = agents.revise(t, challenge, verifications, risk)
    revised = signal.apply_revision(t, first, RiskLimits())
    # A second pass over the same thesis must not keep stacking the same delta
    challenge2 = agents.contrarian(revised)
    verifications2 = agents.verifier(revised, challenge2)
    second = agents.revise(revised, challenge2, verifications2, risk)
    assert second.composite_delta == pytest.approx(0.0)


def test_loop_converges_and_improves_calibration():
    t = _thesis()
    agents = RuleBasedAgents()
    result = run_loop("TEST.NS", t, RiskLimits(), agents, max_iterations=4)
    assert result.reason in ("converged", "max_iterations", "direction_flip", "risk_reject")
    assert result.iterations
    assert result.final_score >= result.starting_score
    # the loop must not run away
    assert len(result.iterations) <= 4


def test_loop_respects_risk_reject():
    t = _thesis()
    t.indicators["ann_vol_pct"] = 200.0
    agents = RuleBasedAgents()
    result = run_loop("TEST.NS", t, RiskLimits(max_ann_vol_pct=80.0), agents, max_iterations=3)
    assert result.reason == "risk_reject"
    assert result.thesis.direction == "NEUTRAL"
