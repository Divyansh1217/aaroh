"""Validation harness — does the reasoning actually help?

The deterministic scorer and the LLM-assisted loop are run over the same
sampled dates, paper-traded with real costs, and compared. Until this says the
reasoning layer beats the baseline out-of-sample, the reasoning layer is
decoration.

This is the harness that should gate every new feature.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..core import signal
from ..core.backtest import forward_return
from ..models import RiskLimits


@dataclass
class ValidationResult:
    symbol: str
    samples: int
    horizon: int
    baseline: dict = field(default_factory=dict)
    assisted: dict = field(default_factory=dict)

    @property
    def verdict(self) -> str:
        a = self.assisted.get("avg_net_pct")
        b = self.baseline.get("avg_net_pct")
        if a is None or b is None:
            return "insufficient"
        return "helps" if a > b + 0.25 else ("hurts" if a < b - 0.25 else "neutral")

    def as_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "samples": self.samples,
            "horizon": self.horizon,
            "baseline": self.baseline,
            "assisted": self.assisted,
            "verdict": self.verdict,
        }


def _paper_trade(df, thesis, *, horizon: int, cost_buy_pct: float,
                 cost_sell_pct: float) -> float | None:
    """Forward net return of a thesis over the bars that follow the signal."""
    return forward_return(df, thesis, horizon=horizon, cost_buy_pct=cost_buy_pct,
                          cost_sell_pct=cost_sell_pct)


def run_validation(symbol: str, df, limits: RiskLimits, agents=None, *,
                   samples: int = 8, horizon: int = 20, cost_buy_pct: float = 0.1366,
    cost_sell_pct: float = 0.1246,
                   seed: int = 7) -> ValidationResult:
    """Compare the deterministic thesis against the LLM-assisted one.

    ``agents`` may be ``None`` — then only the baseline is measured and the
    verdict is ``insufficient``.
    """
    n = len(df)
    if n < 250:
        return ValidationResult(symbol, 0, horizon)

    rng = random.Random(seed)
    start, end = 200, n - horizon - 1
    if end <= start:
        return ValidationResult(symbol, 0, horizon)
    idx = sorted(rng.sample(range(start, end), min(samples, end - start)))

    base_returns: list[float] = []
    assist_returns: list[float] = []

    for i in idx:
        window = df.iloc[: i + 1]
        forward = df.iloc[i + 1: i + 1 + horizon]
        if forward.empty:
            continue
        thesis = signal.build_thesis(symbol, window, limits, {})
        b = _paper_trade(forward, thesis, horizon=horizon, cost_buy_pct=cost_buy_pct,
                         cost_sell_pct=cost_sell_pct)
        if b is not None:
            base_returns.append(b)

        if agents is not None:
            try:
                from ..service.loop import run_loop

                res = run_loop(symbol, thesis, limits, agents, max_iterations=2)
                a = _paper_trade(forward, res.thesis, horizon=horizon, cost_buy_pct=cost_buy_pct,
                         cost_sell_pct=cost_sell_pct)
                if a is not None:
                    assist_returns.append(a)
            except Exception:
                continue

    def summarise(rets: list[float]) -> dict:
        if not rets:
            return {}
        wins = [r for r in rets if r > 0]
        gross_w = sum(r for r in rets if r > 0)
        gross_l = abs(sum(r for r in rets if r < 0))
        return {
            "n": len(rets),
            "win_rate": round(len(wins) / len(rets) * 100, 1),
            "avg_net_pct": round(sum(rets) / len(rets), 2),
            "profit_factor": round(gross_w / gross_l, 2) if gross_l else None,
        }

    return ValidationResult(
        symbol=symbol,
        samples=len(base_returns),
        horizon=horizon,
        baseline=summarise(base_returns),
        assisted=summarise(assist_returns),
    )
