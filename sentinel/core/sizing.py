"""Tier 3: sizing and portfolio construction.

Two ideas that matter more than the entry signal:

* **Equal risk contribution.** Size each position so it contributes the same
  amount of risk, measured by ATR, not by a flat percentage. A volatile name
  gets a smaller position; a quiet one gets a larger one.
* **Correlation-aware caps.** Eight Indian large-caps move together. A cap that
  ignores correlation lets you take the same bet five times.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class PortfolioState:
    capital: float
    positions: list[dict] = field(default_factory=list)

    def notional(self) -> float:
        return sum(float(p["qty"]) * float(p["entry"]) for p in self.positions)

    def exposure_pct(self) -> float:
        return round(self.notional() / self.capital * 100, 2) if self.capital else 0.0


def atr_size(capital: float, risk_pct: float, entry: float, atr: float,
             max_position_pct: float = 25.0) -> int:
    """Shares so that one ATR of adverse move costs ``risk_pct`` of capital."""
    if not atr or entry <= 0:
        return 0
    qty = (capital * risk_pct / 100) / atr
    cap = (capital * max_position_pct / 100) / entry
    return int(min(qty, cap))


def equal_risk_weights(atrs: dict[str, float], capital: float,
                       risk_pct: float = 1.0) -> dict[str, int]:
    """Shares per symbol so each contributes the same rupee risk per ATR."""
    return {sym: atr_size(capital, risk_pct, 1.0, atr) for sym, atr in atrs.items()}


def correlation_matrix(frames: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rets = {}
    for sym, df in frames.items():
        if df is None or len(df) < 30:
            continue
        rets[sym] = df["close"].astype(float).pct_change(fill_method=None).dropna()
    if len(rets) < 2:
        return pd.DataFrame()
    return pd.DataFrame(rets).corr()


def effective_bets(corr: pd.DataFrame) -> float:
    """How many independent bets the book really holds.

    ``1 / sum(w^2)`` on the correlation-weighted portfolio. A book of five
    identical bets scores near 1, not 5 — which is the number that matters.
    """
    if corr.empty:
        return 0.0
    n = len(corr)
    w = np.ones(n) / n
    port_var = float(w @ corr.values @ w)
    return round(1.0 / port_var, 2) if port_var > 0 else 0.0


def gates(state: PortfolioState, symbol: str, qty: int, price: float,
          max_position_pct: float = 25.0, max_total_pct: float = 80.0,
          max_concurrent: int = 3) -> tuple[bool, str]:
    if qty <= 0:
        return False, "zero size"
    if len(state.positions) >= max_concurrent:
        return False, f"max {max_concurrent} concurrent positions"
    if symbol in {p["symbol"] for p in state.positions}:
        return False, "already holding"
    notional = qty * price
    if notional > state.capital * max_position_pct / 100:
        return False, f"position > {max_position_pct}% of capital"
    if state.notional() + notional > state.capital * max_total_pct / 100:
        return False, f"total exposure > {max_total_pct}%"
    return True, "ok"
