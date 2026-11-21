"""Tier 4: what a trade actually costs, and whether it survives stress.

The old model used a flat 0.15% + 0.10% slippage. That hides the real
structure: in India the sell-side STT and the buy-side stamp duty dominate,
and they are not symmetric. This module itemises them and lets you re-run the
whole paper history at 2x the assumed slippage.

Nothing here changes the signal. It stops the cost line from being a guess.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class CostModel:
    """Indian delivery equity, one round trip, as fractions of notional."""

    stt_buy: float = 0.0010        # 0.10%
    stt_sell: float = 0.0010       # 0.10%
    exchange_buy: float = 0.0000297
    exchange_sell: float = 0.0000297
    sebi: float = 0.000001
    gst: float = 0.18              # on exchange + sebi (+ brokerage, zero here)
    stamp_buy: float = 0.00015     # 0.015%
    stamp_sell: float = 0.00003    # 0.003%
    slippage_entry: float = 0.0010
    slippage_exit: float = 0.0010

    def buy(self, notional: float) -> dict:
        base = self.stt_buy + self.exchange_buy + self.sebi
        gst = base * self.gst
        stamp = self.stamp_buy
        slip = self.slippage_entry
        return {"stt": round(notional * self.stt_buy, 2),
                "exchange": round(notional * self.exchange_buy, 2),
                "sebi": round(notional * self.sebi, 2),
                "gst": round(notional * gst, 2),
                "stamp": round(notional * stamp, 2),
                "slippage": round(notional * slip, 2),
                "total": round(notional * (base + gst + stamp + slip), 2),
                "pct": round((base + gst + stamp + slip) * 100, 4)}

    def sell(self, notional: float) -> dict:
        base = self.stt_sell + self.exchange_sell + self.sebi
        gst = base * self.gst
        stamp = self.stamp_sell
        slip = self.slippage_exit
        return {"stt": round(notional * self.stt_sell, 2),
                "exchange": round(notional * self.exchange_sell, 2),
                "sebi": round(notional * self.sebi, 2),
                "gst": round(notional * gst, 2),
                "stamp": round(notional * stamp, 2),
                "slippage": round(notional * slip, 2),
                "total": round(notional * (base + gst + stamp + slip), 2),
                "pct": round((base + gst + stamp + slip) * 100, 4)}

    def round_trip_pct(self) -> float:
        """Total friction as a percentage of the traded notional."""
        return round(self.buy(1.0)["pct"] + self.sell(1.0)["pct"], 4)

    def round_trip_rupees(self, notional: float) -> float:
        return round(self.buy(notional)["total"] + self.sell(notional)["total"], 2)

    def summary(self, notional: float = 1_000_000.0) -> dict:
        b, s = self.buy(notional), self.sell(notional)
        return {"notional": notional, "buy": b, "sell": s,
                "round_trip_rupees": round(b["total"] + s["total"], 2),
                "round_trip_pct": round(b["pct"] + s["pct"], 4),
                "vs_flat_assumption_pct": round(0.25, 4)}


DEFAULT = CostModel()


def stress(slippage_multiplier: float = 2.0, cost: CostModel | None = None) -> CostModel:
    """Re-price the same trade with worse execution."""
    c = cost or DEFAULT
    return CostModel(
        stt_buy=c.stt_buy, stt_sell=c.stt_sell,
        exchange_buy=c.exchange_buy, exchange_sell=c.exchange_sell,
        sebi=c.sebi, gst=c.gst,
        stamp_buy=c.stamp_buy, stamp_sell=c.stamp_sell,
        slippage_entry=c.slippage_entry * slippage_multiplier,
        slippage_exit=c.slippage_exit * slippage_multiplier,
    )
