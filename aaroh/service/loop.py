"""The self-reasoning iteration engine.

One iteration is: challenge -> verify -> risk -> revise -> score. The loop
stops when the thesis stops improving, when a revision flips the direction,
when the risk agent rejects it, or when the iteration budget runs out.

The stopping rule is the important part. More iterations do not mean a better
answer — the loop maximises an objective, data-grounded score and returns the
best thesis it saw, so it cannot simply talk itself into more confidence.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .agents import Challenge, RiskAssessment, Verification
from ..core import signal
from ..models import RiskLimits, Thesis


@dataclass
class Iteration:
    index: int
    challenge: Challenge
    verifications: list[Verification]
    risk: RiskAssessment
    revision: signal.Revision
    resulting_thesis: Thesis
    score: float


@dataclass
class LoopResult:
    symbol: str
    thesis: Thesis
    iterations: list[Iteration] = field(default_factory=list)
    backend: str = "rule-based"
    models: list[str] = field(default_factory=list)
    duration_ms: int = 0
    reason: str = ""
    starting_score: float = 0.0

    @property
    def final_score(self) -> float:
        return signal.decision_score(self.thesis)

    def as_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "backend": self.backend,
            "models": self.models,
            "iterations": len(self.iterations),
            "reason": self.reason,
            "duration_ms": self.duration_ms,
            "starting_score": self.starting_score,
            "final_score": self.final_score,
            "thesis": self.thesis.as_dict(),
            "trace": [
                {
                    "index": it.index,
                    "challenge_points": it.challenge.points,
                    "verifications": [v.__dict__ for v in it.verifications],
                    "risk": it.risk.__dict__,
                    "revision": {
                        "direction": it.revision.direction,
                        "composite_delta": it.revision.composite_delta,
                        "rationale": it.revision.rationale,
                    },
                    "resulting": {
                        "direction": it.resulting_thesis.direction,
                        "composite": it.resulting_thesis.composite,
                        "confidence": round(it.resulting_thesis.confidence, 1),
                    },
                    "score": it.score,
                }
                for it in self.iterations
            ],
        }


def run_loop(
    symbol: str,
    thesis: Thesis,
    limits: RiskLimits,
    agents,
    *,
    max_iterations: int = 3,
    improvement_threshold: float = 0.05,
) -> LoopResult:
    t0 = time.time()
    best = thesis
    best_score = signal.decision_score(thesis)
    starting_score = best_score
    history: list[Iteration] = []
    prev = thesis
    reason = "max_iterations"

    for i in range(max_iterations):
        challenge = agents.contrarian(prev)
        verifications = agents.verifier(prev, challenge)
        risk = agents.risk(prev, limits)
        revision = agents.revise(prev, challenge, verifications, risk)
        new = signal.apply_revision(prev, revision, limits)
        score = signal.decision_score(new)

        history.append(Iteration(i + 1, challenge, verifications, risk, revision, new, score))

        if score > best_score + improvement_threshold:
            best, best_score = new, score

        if risk.verdict == "reject":
            best, best_score = new, score
            reason = "risk_reject"
            break
        if new.direction != prev.direction:
            best, best_score = new, score
            reason = "direction_flip"
            break
        if abs(new.composite - prev.composite) < 0.25:
            reason = "converged"
            break
        prev = new

    models = list(getattr(agents, "models_used", []) or [])
    return LoopResult(
        symbol=symbol,
        thesis=best,
        iterations=history,
        backend=getattr(agents, "backend", "rule-based"),
        models=models,
        duration_ms=int((time.time() - t0) * 1000),
        reason=reason,
        starting_score=starting_score,
    )
