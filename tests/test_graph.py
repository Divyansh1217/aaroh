"""The LangGraph port must agree with the loop it replaces."""
import pytest

from aaroh.core.signal import RiskLimits, Thesis
from aaroh.service.agents import RuleBasedAgents
from aaroh.service.graph import build_graph, run_graph
from aaroh.service.loop import run_loop


def _thesis(**kw):
    t = Thesis(
        symbol="TEST.NS", price=100.0, direction="BUY", confidence=70.0,
        composite=3.0, reasons=["a"], contrarian=["b"],
        indicators={"price": 100.0, "atr14": 2.0, "ann_vol_pct": 20.0},
    )
    t.indicators.update(kw)
    return t


def test_graph_compiles_and_exposes_nodes():
    app = build_graph()
    assert app is not None
    nodes = set(app.get_graph().nodes)
    for expected in ("challenge", "verify", "risk", "revise", "apply"):
        assert expected in nodes, f"{expected} missing from {nodes}"


@pytest.mark.parametrize("seed_thesis", [
    _thesis(),
    _thesis(ann_vol_pct=200.0),          # forces a risk rejection
    _thesis(composite=-4.0, direction="SELL"),
], ids=["plain", "risk_reject", "bearish"])
def test_graph_matches_the_loop(seed_thesis):
    agents = RuleBasedAgents()
    limits = RiskLimits(max_ann_vol_pct=80.0)
    loop = run_loop("TEST.NS", seed_thesis, limits, agents, max_iterations=3)
    graph = run_graph("TEST.NS", seed_thesis, limits, agents, max_iterations=3)

    assert graph.reason == loop.reason
    assert len(graph.iterations) == len(loop.iterations)
    assert graph.final_score == pytest.approx(loop.final_score)
    assert graph.thesis.direction == loop.thesis.direction
    assert graph.thesis.composite == pytest.approx(loop.thesis.composite)


def test_graph_stops_at_the_iteration_cap():
    agents = RuleBasedAgents()
    result = run_graph("TEST.NS", _thesis(), RiskLimits(), agents, max_iterations=2)
    assert len(result.iterations) <= 2
