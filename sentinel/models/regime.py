"""Market-regime model: what kind of market the signal is being read in."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Regime:
    kind: str                    # trending | range | high_vol
    trend_strength: float        # 0..1, how decisive the trend is
    range_width_pct: float       # Bollinger width as % of price
    ann_vol_pct: float
    note: str = ""

    @property
    def tradeable(self) -> bool:
        """False when the regime makes momentum signals unreliable."""
        return self.kind != "high_vol" or self.trend_strength > 0.6

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "trend_strength": round(self.trend_strength, 3),
            "range_width_pct": round(self.range_width_pct, 2),
            "ann_vol_pct": round(self.ann_vol_pct, 2),
            "note": self.note,
            "tradeable": self.tradeable,
        }
