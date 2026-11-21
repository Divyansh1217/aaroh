"""Portfolio-level risk, derived from the open decisions in the ledger."""
from __future__ import annotations

from ..models.portfolio import PortfolioState, Position
from . import ledger


def state_from_ledger(capital: float) -> PortfolioState:
    positions: list[Position] = []
    for r in ledger.open_decisions():
        if r.get("direction") == "NEUTRAL":
            continue
        positions.append(
            Position(
                decision_id=int(r["id"]),
                symbol=r["symbol"],
                direction=r["direction"],
                qty=float(r.get("qty") or 0),
                entry=float(r.get("entry") or 0),
                stop=r.get("stop"),
                target=r.get("target"),
                risk_rupees=r.get("risk_rupees"),
                ts=r.get("ts", ""),
            )
        )
    return PortfolioState(capital=capital, positions=positions)


def gate_order(state: PortfolioState, *, symbol: str, qty: float, price: float,
               max_position_pct: float, max_total_pct: float = 80.0) -> tuple[bool, str]:
    """Portfolio gate run before a receipt is issued."""
    return state.can_open(
        symbol=symbol, qty=qty, price=price,
        max_position_pct=max_position_pct, max_total_pct=max_total_pct,
    )
