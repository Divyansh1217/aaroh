"""The reasoning loop expressed as a LangGraph state machine.

``run_loop`` in ``loop.py`` is the same process written as a ``for`` loop. This
module rebuilds it as an explicit graph — nodes for the contrarian challenge,
verification, risk and revision, and a conditional edge that decides whether to
iterate again or stop — so the orchestration is inspectable and the stop
conditions live in one place rather than in the middle of a loop body.

The two are interchangeable: ``run_graph`` returns the same ``LoopResult`` and
``test_graph.py`` asserts they agree.
"""
from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from ..core import signal
from .loop import Iteration, LoopResult


class LoopState(TypedDict, total=False):
    symbol: str
    limits: object
    agents: object
    prev: object
    best: object
    best_score: float
    iteration: int
    max_iterations: int
    improvement_threshold: float
    history: list
    reason: str
    # per-iteration scratch. LangGraph rejects a node name that is also a state
    # key, so the two values that would collide carry a _view suffix.
    challenge_view: object
    verifications: list
    risk_view: object
    revision: object
    candidate: object
    candidate_score: float


def build_graph():
    """Compile the reasoning loop into a LangGraph graph."""
    g = StateGraph(LoopState)

    g.add_node("challenge", _challenge)
    g.add_node("verify", _verify)
    g.add_node("risk", _risk)
    g.add_node("revise", _revise)
    g.add_node("apply", _apply)

    g.add_edge(START, "challenge")
    g.add_edge("challenge", "verify")
    g.add_edge("verify", "risk")
    g.add_edge("risk", "revise")
    g.add_edge("revise", "apply")
    g.add_conditional_edges("apply", _route, {"iterate": "challenge", "stop": END})
    return g.compile()


# ---------------------------------------------------------------- nodes


def _challenge(s: LoopState) -> dict:
    return {"challenge_view": s["agents"].contrarian(s["prev"])}


def _verify(s: LoopState) -> dict:
    return {"verifications": s["agents"].verifier(s["prev"], s["challenge_view"])}


def _risk(s: LoopState) -> dict:
    return {"risk_view": s["agents"].risk(s["prev"], s["limits"])}


def _revise(s: LoopState) -> dict:
    return {"revision": s["agents"].revise(
        s["prev"], s["challenge_view"], s["verifications"], s["risk_view"])}


def _apply(s: LoopState) -> dict:
    new = signal.apply_revision(s["prev"], s["revision"], s["limits"])
    score = signal.decision_score(new)
    history = list(s.get("history") or [])
    history.append(Iteration(s["iteration"], s["challenge_view"], s["verifications"],
                             s["risk_view"], s["revision"], new, score))

    best, best_score = s["best"], s["best_score"]
    if score > best_score + s["improvement_threshold"]:
        best, best_score = new, score

    reason = "max_iterations"
    if s["risk_view"].verdict == "reject":
        best, best_score = new, score
        reason = "risk_reject"
    elif new.direction != s["prev"].direction:
        best, best_score = new, score
        reason = "direction_flip"
    elif abs(new.composite - s["prev"].composite) < 0.25:
        reason = "converged"

    return {"candidate": new, "candidate_score": score, "history": history,
            "best": best, "best_score": best_score, "reason": reason,
            "iteration": s["iteration"] + 1}


def _route(s: LoopState) -> str:
    """Stop on a risk rejection, a direction flip, convergence, or the cap.

    ``iteration`` has already been advanced by ``apply``, so it counts completed
    rounds; stop once the next round would exceed the cap.
    """
    if s["reason"] in ("risk_reject", "direction_flip", "converged"):
        return "stop"
    if s["iteration"] > s["max_iterations"]:
        return "stop"
    return "iterate"


def run_graph(symbol: str, thesis, limits, agents, *,
              max_iterations: int = 3,
              improvement_threshold: float = 0.05) -> LoopResult:
    """Run the reasoning loop as a graph. Same result as ``run_loop``."""
    app = build_graph()
    state = app.invoke({
        "symbol": symbol,
        "limits": limits,
        "agents": agents,
        "prev": thesis,
        "best": thesis,
        "best_score": signal.decision_score(thesis),
        "iteration": 1,
        "max_iterations": max_iterations,
        "improvement_threshold": improvement_threshold,
        "history": [],
        "reason": "max_iterations",
    })

    return LoopResult(
        symbol=symbol,
        thesis=state["best"],
        iterations=state["history"],
        backend=getattr(agents, "backend", "rule-based"),
        models=list(getattr(agents, "models_used", []) or []),
        duration_ms=0,
        reason=state["reason"],
        starting_score=signal.decision_score(thesis),
    )
