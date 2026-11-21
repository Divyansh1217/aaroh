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
    adx = float(indicators.get("adx") or 0.0)
    has_adx = adx > 0.0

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

    # ADX is the trend-strength reading; Bollinger bandwidth is a *volatility*
    # reading and must not decide trend. Requiring a narrow band to call a trend
    # meant a strong, volatile uptrend (ADX 50) read as "range" while a flat,
    # low-ADX name read as "trending" — the gate then refused the entire
    # watchlist for the wrong reason.
    if ann_vol >= 60.0:
        kind = "high_vol"
        note = f"annualised volatility {ann_vol:.0f}% — position size down, momentum unreliable"
    elif not has_adx:
        # No ADX in the series (short window, or a source that omits it) — fall
        # back to moving-average alignment rather than refusing everything.
        kind = "trending" if trend_strength >= 0.66 else "range"
        note = (f"moving averages aligned ({trend_strength:.2f}), no ADX available"
                if kind == "trending" else
                f"no decisive trend alignment ({trend_strength:.2f}), no ADX available")
    elif adx >= 25.0 and trend_strength >= 0.5:
        kind = "trending"
        note = f"ADX {adx:.0f} with the moving averages aligned — trend signals are trustworthy"
    elif adx < 20.0 and trend_strength < 0.5:
        kind = "range"
        note = f"ADX {adx:.0f} and no moving-average alignment — mean-reversion, not momentum"
    elif trend_strength >= 0.66 and adx >= 20.0:
        kind = "trending"
        note = f"moving averages aligned, ADX {adx:.0f} — trend present"
    else:
        kind = "range"
        note = f"no decisive trend (ADX {adx:.0f}, alignment {trend_strength:.2f})"

    return Regime(
        kind=kind,
        trend_strength=trend_strength,
        range_width_pct=bb_width or 0.0,
        ann_vol_pct=ann_vol,
        note=note,
    )
