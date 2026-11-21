"""Buy-and-hold the index, measured properly — the benchmark that matters.

Every active strategy has to beat doing nothing. This module measures doing
nothing: total return, CAGR, annualised volatility, Sharpe, and the drawdown
you had to sit through to get it.

Run: ``python run.py benchmark``
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..endpoints import market_data

DEFAULT_BENCHMARKS = [
    "^NSEI",            # Nifty 50 index
    "NIFTYBEES.NS",     # Nifty 50 ETF
    "BANKBEES.NS",      # Nifty Bank ETF
    "^NSEBANK",         # Nifty Bank index
    "GOLDBEES.NS",      # Gold ETF
    "ITBEES.NS",        # Nifty IT ETF
]


@dataclass
class Benchmark:
    symbol: str
    bars: int = 0
    total_return_pct: float | None = None
    cagr_pct: float | None = None
    ann_vol_pct: float | None = None
    sharpe: float | None = None
    max_drawdown_pct: float | None = None
    return_1y_pct: float | None = None
    available: bool = True
    error: str | None = None

    def as_dict(self) -> dict:
        return {
            "symbol": self.symbol, "bars": self.bars,
            "total_return_pct": self.total_return_pct,
            "cagr_pct": self.cagr_pct,
            "ann_vol_pct": self.ann_vol_pct,
            "sharpe": self.sharpe,
            "max_drawdown_pct": self.max_drawdown_pct,
            "return_1y_pct": self.return_1y_pct,
            "available": self.available, "error": self.error,
        }


def measure(symbol: str, period: str = "3y") -> Benchmark:
    try:
        df = market_data.to_frame(market_data.history(symbol, period=period, interval="1d"))
    except Exception as e:  # noqa: BLE001 — an unreachable index is not fatal
        return Benchmark(symbol=symbol, available=False, error=f"{type(e).__name__}: {e}")
    if df is None or len(df) < 30:
        return Benchmark(symbol=symbol, available=False, error="not enough history")

    close = df["close"].astype(float)
    eq = close / close.iloc[0]
    peak = eq.cummax()
    mdd = float(((eq - peak) / peak).min() * 100)
    years = len(close) / 252.0
    total = float((close.iloc[-1] / close.iloc[0] - 1) * 100)
    cagr = float(((close.iloc[-1] / close.iloc[0]) ** (1 / years) - 1) * 100) if years > 0 else None
    ret = close.pct_change(fill_method=None).dropna()
    vol = float(ret.std() * np.sqrt(252) * 100)
    sharpe = float((ret.mean() - 0.02 / 252) / ret.std() * np.sqrt(252)) if ret.std() else None
    r1 = (float((close.iloc[-1] / close.iloc[-253] - 1) * 100) if len(close) > 253 else None)
    return Benchmark(symbol=symbol, bars=len(close), total_return_pct=round(total, 2),
                     cagr_pct=round(cagr, 2) if cagr is not None else None,
                     ann_vol_pct=round(vol, 2),
                     sharpe=round(sharpe, 2) if sharpe is not None else None,
                     max_drawdown_pct=round(mdd, 2),
                     return_1y_pct=round(r1, 2) if r1 is not None else None)


def run(symbols=None, period: str = "3y") -> list[dict]:
    return [measure(s, period).as_dict() for s in (symbols or DEFAULT_BENCHMARKS)]


def compare(strategy_return_pct: float | None, benchmarks: list[dict]) -> dict:
    """How far the strategy is behind the easiest alternative."""
    best = max((b for b in benchmarks if b.get("available")), key=lambda b: b["cagr_pct"] or -99,
               default=None)
    if not best or strategy_return_pct is None:
        return {"best_benchmark": best, "gap_pct_points": None}
    return {
        "best_benchmark": best["symbol"],
        "best_cagr_pct": best["cagr_pct"],
        "strategy_cagr_pct": strategy_return_pct,
        "gap_pct_points": round(best["cagr_pct"] - strategy_return_pct, 2),
    }
