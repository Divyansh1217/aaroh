"""Domain models for the reasoning agents' intermediate output."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Challenge:
    points: list[str] = field(default_factory=list)
    severity: float = 0.0
    evidence: dict = field(default_factory=dict)


@dataclass
class Verification:
    claim: str
    status: str = "unverifiable"   # verified | refuted | unverifiable
    detail: str = ""


@dataclass
class RiskAssessment:
    verdict: str = "accept"        # accept | reduce | reject
    risk_reward: float | None = None
    max_drawdown_pct: float | None = None
    concerns: list[str] = field(default_factory=list)
    detail: str = ""
