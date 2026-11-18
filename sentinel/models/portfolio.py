"""Portfolio-level risk model: positions, exposure and concentration."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Position:
    decision_id: int
    symbol: str
    direction: str
    qty: float
    entry: float
    stop: float | None = None
    target: float | None = None
    risk_rupees: float | None = None
    ts: str = ""


@dataclass
class PortfolioState:
    capital: float
    positions: list[Position] = field(default_factory=list)
    daily_loss_rupees: float = 0.0
    max_daily_loss_pct: float = 2.0

    def notional(self) -> float:
        return sum(p.qty * p.entry for p in self.positions)

    def exposure_pct(self) -> float:
        return self.notional() / self.capital * 100 if self.capital else 0.0

    def sector_exposure(self) -> dict:
        """Placeholder for sector grouping — filled when a sector map is wired."""
        return {}

    def concentration(self) -> float:
        """Largest single-position share of capital, in percent."""
        if not self.positions or not self.capital:
            return 0.0
        return max(p.qty * p.entry for p in self.positions) / self.capital * 100

    def can_open(self, *, symbol: str, qty: float, price: float, max_position_pct: float,
                 max_total_pct: float) -> tuple[bool, str]:
        """Portfolio-level gate, checked before a receipt is issued."""
        value = qty * price
        if value <= 0:
            return False, "invalid order value"
        if value / self.capital * 100 > max_position_pct:
            return False, f"position {value / self.capital * 100:.1f}% exceeds {max_position_pct:.0f}% cap"
        if (self.notional() + value) / self.capital * 100 > max_total_pct:
            return False, f"total exposure would reach {(self.notional() + value) / self.capital * 100:.1f}%"
        if any(p.symbol == symbol for p in self.positions):
            return False, f"already holding {symbol} — one position per symbol"
        if self.daily_loss_rupees >= self.capital * self.max_daily_loss_pct / 100:
            return False, "daily loss limit reached — no new entries"
        return True, "ok"

    def as_dict(self) -> dict:
        return {
            "capital": self.capital,
            "positions": [p.__dict__ for p in self.positions],
            "notional": round(self.notional(), 2),
            "exposure_pct": round(self.exposure_pct(), 2),
            "concentration_pct": round(self.concentration(), 2),
        }
