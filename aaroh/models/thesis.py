"""Domain models: the thesis and the reasoned changes made to it."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RiskLimits:
    capital: float = 1_000_000.0
    risk_per_trade_pct: float = 1.0
    max_position_pct: float = 25.0
    atr_stop_mult: float = 1.5
    reward_risk: float = 2.0
    max_ann_vol_pct: float = 80.0

    @classmethod
    def from_dict(cls, d: dict) -> "RiskLimits":
        d = d or {}
        return cls(
            capital=float(d.get("capital", 1_000_000)),
            risk_per_trade_pct=float(d.get("risk_per_trade_pct", 1.0)),
            max_position_pct=float(d.get("max_position_pct", 25.0)),
            atr_stop_mult=float(d.get("atr_stop_mult", 1.5)),
            reward_risk=float(d.get("reward_risk", 2.0)),
            max_ann_vol_pct=float(d.get("max_ann_vol_pct", 80.0)),
        )


@dataclass
class Revision:
    """A reasoned change to a thesis, produced by the synthesis agent."""

    direction: str | None = None
    composite_delta: float = 0.0
    confidence_delta: float = 0.0
    rationale: str = ""
    add_reasons: list[str] = field(default_factory=list)
    add_contrarian: list[str] = field(default_factory=list)
    drop_contrarian: list[str] = field(default_factory=list)


@dataclass
class Thesis:
    symbol: str
    price: float
    direction: str                 # BUY / SELL / NEUTRAL
    confidence: float              # 0..100
    composite: float               # -5..+5
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    qty: float | None = None
    risk_rupees: float | None = None
    reasons: list[str] = field(default_factory=list)
    contrarian: list[str] = field(default_factory=list)
    rationale: str = ""            # plain-language "why this is a trade"
    indicators: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)   # claim -> source indicator

    def as_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "price": self.price,
            "direction": self.direction,
            "confidence": round(self.confidence, 1),
            "composite": round(self.composite, 2),
            "rationale": self.rationale,
            "entry": self.entry,
            "stop": self.stop,
            "target": self.target,
            "qty": self.qty,
            "risk_rupees": self.risk_rupees,
            "reasons": self.reasons,
            "contrarian": self.contrarian,
            "evidence": self.evidence,
            "indicators": {
                k: (round(v, 4) if isinstance(v, float) else v)
                for k, v in self.indicators.items()
            },
            "meta": self.meta,
        }
