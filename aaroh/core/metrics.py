"""Risk-adjusted performance. Profit factor and total return hide the risk.

A strategy can have PF 1.3 and still be unbearable if the wins are tiny and
the drawdown is 40%. Sharpe and Sortino are the numbers that say whether the
return was *earned* or *survived*.
"""
from __future__ import annotations

import numpy as np


def sharpe(returns, risk_free: float = 0.02, periods: int = 252) -> float | None:
    """Annualised. ``returns`` is a per-period simple-return series."""
    r = np.asarray([x for x in returns if x is not None], dtype=float)
    if len(r) < 5 or r.std() == 0:
        return None
    excess = r - risk_free / periods
    return round(float(excess.mean() / r.std() * np.sqrt(periods)), 3)


def sortino(returns, risk_free: float = 0.02, periods: int = 252) -> float | None:
    """Like Sharpe, but only downside deviation is penalised."""
    r = np.asarray([x for x in returns if x is not None], dtype=float)
    if len(r) < 5:
        return None
    downside = r[r < 0]
    if len(downside) < 2 or downside.std() == 0:
        return None
    excess = r - risk_free / periods
    return round(float(excess.mean() / downside.std() * np.sqrt(periods)), 3)


def drawdown_curve(returns) -> list[float]:
    """Equity curve starting at 1.0."""
    eq, out = 1.0, []
    for r in returns:
        if r is None:
            out.append(eq)
            continue
        eq *= 1 + r
        out.append(eq)
    return out


def max_drawdown(returns) -> float | None:
    curve = drawdown_curve(returns)
    if not curve:
        return None
    peak, worst = curve[0], 0.0
    for v in curve:
        peak = max(peak, v)
        worst = min(worst, (v - peak) / peak if peak else 0.0)
    return round(float(worst), 4)


def from_trades(pnls: list[float], capital: float,
                periods: int = 252) -> dict:
    """Per-trade return series → Sharpe, Sortino, drawdown, hit rate."""
    rets = [p / capital for p in pnls] if capital else []
    return {
        "trades": len(pnls),
        "net": round(sum(pnls), 2),
        "hit_rate": round(sum(1 for p in pnls if p > 0) / len(pnls) * 100, 1) if pnls else None,
        "sharpe": sharpe(rets),
        "sortino": sortino(rets),
        "max_drawdown": max_drawdown(rets),
    }
