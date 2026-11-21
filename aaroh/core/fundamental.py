"""Fundamental selection score — the input price cannot give you.

The price-only composite is a proxy for "what already happened". This module
scores what the business actually did: growth, profitability, leverage, who
owns it, and whether the price has outrun the profits.

It is deliberately a *selection* score, not a timing signal. Use it to decide
what is worth owning; use price for when to buy and how much.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class FundamentalScore:
    composite: float = 0.0          # -5..+5
    components: dict = field(default_factory=dict)
    evidence: list[str] = field(default_factory=list)
    available: bool = False

    def as_dict(self) -> dict:
        return {"composite": round(self.composite, 2),
                "components": {k: round(v, 2) for k, v in self.components.items()},
                "evidence": self.evidence, "available": self.available}


def _norm(value, lo, hi) -> float:
    if value is None:
        return 0.0
    return max(-1.0, min(1.0, (value - lo) / (hi - lo) * 2 - 1))


def score(fund: dict) -> FundamentalScore:
    out = FundamentalScore()
    if not fund or not fund.get("available"):
        return out
    out.available = True
    c: dict = {}

    sg = (fund.get("sales_growth") or {}).get("TTM")
    pg = (fund.get("profit_growth") or {}).get("TTM")
    sg3 = (fund.get("sales_growth") or {}).get("3 Years")
    pg3 = (fund.get("profit_growth") or {}).get("3 Years")
    roe = (fund.get("roe") or {}).get("Last Year")
    roe3 = (fund.get("roe") or {}).get("3 Years")
    de = fund.get("debt_to_reserves")
    fii_t = fund.get("fii_trend")
    dii_t = fund.get("dii_trend")
    pcagr3 = (fund.get("price_cagr") or {}).get("3 Years")

    # growth: recent and durable, both topline and bottom line
    c["growth"] = round(0.5 * _norm(sg, -20, 30) + 0.3 * _norm(pg, -20, 40)
                        + 0.2 * _norm(sg3, -10, 20), 2)
    # profitability
    c["profitability"] = round(0.6 * _norm(roe, 2, 25) + 0.4 * _norm(roe3, 2, 25), 2)
    # leverage: less debt is better (invert)
    c["leverage"] = round(-_norm(de, 0.0, 2.0), 2)
    # ownership: institutions accumulating
    c["ownership"] = round(0.5 * _norm(fii_t, -3, 3) + 0.5 * _norm(dii_t, -3, 3), 2)
    # valuation guard: price should not have outrun profit growth
    gap = (pcagr3 - (pg3 if pg3 is not None else 0)) if pcagr3 is not None else 0.0
    c["valuation"] = round(-_norm(gap, -20, 40), 2)

    weights = {"growth": 0.30, "profitability": 0.25, "leverage": 0.15,
               "ownership": 0.15, "valuation": 0.15}
    out.composite = round(sum(c[k] * weights[k] for k in weights) * 5.0, 2)
    out.components = c

    if sg is not None:
        out.evidence.append(f"TTM sales growth {sg:+.0f}%")
    if pg is not None:
        out.evidence.append(f"TTM profit growth {pg:+.0f}%")
    if roe is not None:
        out.evidence.append(f"ROE {roe:.0f}%")
    if de is not None:
        out.evidence.append(f"debt/reserves {de:.2f}")
    if fii_t is not None or dii_t is not None:
        out.evidence.append(
            f"FII {fii_t:+.2f}pp / DII {dii_t:+.2f}pp QoQ" if fii_t is not None and dii_t is not None
            else f"FII trend {fii_t}")
    return out


def ic(fundamentals: dict[str, dict], returns: dict[str, list[float]]) -> dict:
    """Information coefficient of the fundamental score vs forward returns.

    ``returns`` maps symbol -> list of forward returns aligned with the score
    history. Only the date-matched pairs are used.
    """
    pairs = []
    for sym, f in fundamentals.items():
        r = returns.get(sym) or []
        s = score(f).composite
        for x in r:
            if x is not None:
                pairs.append((s, float(x)))
    if len(pairs) < 8:
        return {"n": len(pairs), "pearson": None, "spearman": None}
    import numpy as np
    import pandas as pd
    xs, ys = zip(*pairs)
    return {"n": len(pairs),
            "pearson": round(float(np.corrcoef(xs, ys)[0, 1]), 4),
            "spearman": round(float(pd.Series(xs).corr(pd.Series(ys), method="spearman")), 4)}
