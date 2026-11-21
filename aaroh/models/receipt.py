"""Order summary / transaction receipt model.

A receipt is what a person reads to know exactly what the system decided to
buy or sell, at what price, with what risk, and why. It is generated for every
decision and persisted under ``data/receipts/`` as both text and JSON.

Paper-trading only — a receipt is a record of intent, never an order.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path

from ..core.config import DATA_DIR

DISCLAIMER = "PAPER TRADE ONLY — no real order was placed. Nothing here is investment advice."


@dataclass
class OrderReceipt:
    symbol: str
    direction: str                 # BUY / SELL / NEUTRAL
    qty: float | None
    entry: float | None
    stop: float | None
    target: float | None
    risk_rupees: float | None
    confidence: float
    composite: float
    decision_score: float
    rationale: str
    reasons: list[str] = field(default_factory=list)
    contrarian: list[str] = field(default_factory=list)
    models: list[str] = field(default_factory=list)
    backend: str = "rule-based"
    decision_id: int | None = None
    regime: dict = field(default_factory=dict)
    ts: str = field(default_factory=lambda: dt.datetime.now().isoformat(timespec="seconds"))
    receipt_id: str = ""

    def __post_init__(self) -> None:
        if not self.receipt_id:
            d = self.ts.replace(":", "").replace("-", "").replace("T", "_")[:15]
            self.receipt_id = f"{self.symbol.replace('.', '-')}-{d}"

    # -- rendering ---------------------------------------------------------
    def render(self) -> str:
        L = [
            "=" * 66,
            f"  ORDER SUMMARY / TRANSACTION RECEIPT   {self.receipt_id}",
            "=" * 66,
            f"  date        {self.ts[:19]}",
            f"  symbol      {self.symbol}",
            f"  side        {self.direction}",
            "",
            "  WHY",
            f"    {self.rationale or '(no rationale recorded)'}",
            "",
        ]
        if self.direction != "NEUTRAL":
            L += [
                "  ORDER",
                f"    quantity    {_qty(self.qty)}",
                f"    entry       {self.entry if self.entry is not None else '-'}",
                f"    stop        {self.stop if self.stop is not None else '-'}",
                f"    target      {self.target if self.target is not None else '-'}",
                f"    risk        ₹{self.risk_rupees:,.0f}" if self.risk_rupees else "    risk        -",
                "",
            ]
        L += [
            "  SCORE",
            f"    composite   {self.composite:+.2f} / 5",
            f"    confidence  {self.confidence:.0f}%",
            f"    decision    {self.decision_score:.2f}",
            "",
        ]
        if self.regime:
            L.append(f"  regime      {self.regime.get('kind', '-')} — {self.regime.get('note', '')}")
            L.append("")
        if self.reasons:
            L.append("  EVIDENCE FOR")
            for r in self.reasons:
                L.append(f"    + {r}")
            L.append("")
        if self.contrarian:
            L.append("  RISKS / BEAR CASE")
            for c in self.contrarian:
                L.append(f"    - {c}")
            L.append("")
        L += [
            f"  engine      {self.backend}" + (f"  models: {', '.join(self.models)}" if self.models else ""),
            f"  decision #{self.decision_id}" if self.decision_id else "",
            "",
            f"  {DISCLAIMER}",
            "=" * 66,
        ]
        return "\n".join(x for x in L if x != "")

    def as_dict(self) -> dict:
        return {
            "receipt_id": self.receipt_id,
            "ts": self.ts,
            "symbol": self.symbol,
            "direction": self.direction,
            "qty": self.qty,
            "entry": self.entry,
            "stop": self.stop,
            "target": self.target,
            "risk_rupees": self.risk_rupees,
            "confidence": round(self.confidence, 1),
            "composite": round(self.composite, 2),
            "decision_score": self.decision_score,
            "rationale": self.rationale,
            "reasons": self.reasons,
            "contrarian": self.contrarian,
            "models": self.models,
            "backend": self.backend,
            "decision_id": self.decision_id,
            "regime": self.regime,
            "disclaimer": DISCLAIMER,
        }

    # -- persistence -------------------------------------------------------
    def save(self, directory: Path | None = None) -> tuple[Path, Path]:
        d = directory or (DATA_DIR / "receipts")
        d.mkdir(parents=True, exist_ok=True)
        txt = d / f"{self.receipt_id}.txt"
        js = d / f"{self.receipt_id}.json"
        txt.write_text(self.render(), encoding="utf-8")
        js.write_text(json.dumps(self.as_dict(), indent=2), encoding="utf-8")
        return txt, js


def _qty(v) -> str:
    if v is None:
        return "-"
    try:
        f = float(v)
        return str(int(f)) if f.is_integer() else f"{f:g}"
    except (TypeError, ValueError):
        return str(v)


def build_receipt(thesis, *, loop_result=None, decision_id: int | None = None,
                  regime: dict | None = None) -> OrderReceipt:
    """Build a receipt from a finished thesis."""
    models = list(getattr(loop_result, "models", []) or []) if loop_result else []
    backend = getattr(loop_result, "backend", "rule-based") if loop_result else "rule-based"
    try:
        from ..core.signal import decision_score
        score = decision_score(thesis)
    except Exception:
        score = 0.0
    return OrderReceipt(
        symbol=thesis.symbol,
        direction=thesis.direction,
        qty=thesis.qty,
        entry=thesis.entry,
        stop=thesis.stop,
        target=thesis.target,
        risk_rupees=thesis.risk_rupees,
        confidence=thesis.confidence,
        composite=thesis.composite,
        decision_score=score,
        rationale=thesis.rationale,
        reasons=list(thesis.reasons),
        contrarian=list(thesis.contrarian),
        models=models,
        backend=backend,
        decision_id=decision_id,
        regime=regime or {},
    )
