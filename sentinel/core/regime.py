"""Market-regime classification.

A momentum signal read in a ranging or high-volatility market is how a
backtest turns into a −50% drawdown. The regime is classified from the same
indicators the scorer uses, and ``tradeable`` says whether a trend-following
signal should be trusted right now.
"""
from __future__ import annotations

from ..models.regime import Regime


def classify(indicators: dict) -> Regime:
    price = float(indicators.get("price") or 0.0)
    sma20 = indicators.get("sma20")
    sma50 = indicators.get("sma50")
    sma200 = indicators.get("sma200")
    bb_width = None
    if price > 0 and indicators.get("bb_mid"):
        bb_width = (indicators["bb_upper"] - indicators["bb_lower"]) / price * 100
    ann_vol = float(indicators.get("ann_vol_pct") or 0.0)

    # Trend strength: how decisively the moving averages are aligned.
    aligned = 0
    total = 0
    if sma20 and sma50:
        total += 1
        aligned += 1 if (price > sma20) == (sma20 > sma50) else 0
    if sma50 and sma200:
        total += 1
        aligned += 1 if (sma50 > sma200) else 0
    if sma20 and sma200:
        total += 1
        aligned += 1 if (price > sma200) else 0
    trend_strength = (aligned / total) if total else 0.0

    if ann_vol >= 60.0:
        kind = "high_vol"
        note = f"annualised volatility {ann_vol:.0f}% — position size down, momentum unreliable"
    elif trend_strength >= 0.66 and bb_width is not None and bb_width < 12.0:
        kind = "trending"
        note = "moving averages aligned and the range is tight — trend signals are trustworthy"
    elif bb_width is not None and bb_width >= 18.0:
        kind = "range"
        note = "wide Bollinger range — mean-reversion, not momentum, is the base rate"
    else:
        kind = "range" if trend_strength < 0.5 else "trending"
        note = "no decisive trend alignment"

    return Regime(
        kind=kind,
        trend_strength=trend_strength,
        range_width_pct=bb_width or 0.0,
        ann_vol_pct=ann_vol,
        note=note,
    )
