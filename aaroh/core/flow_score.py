"""Turn participation and news into a verdict: is the buying in hand?

The user's question, made mechanical: when we want to buy, is *someone else*
buying too, and does the news agree? A price that rises on rising volume with
supportive headlines is a different proposition from a price that rises on
dwindling volume with negative news — and the score should know that.

The adjustment is deliberately bounded (±0.75 on a −5..+5 composite). Flow can
change the conviction, it cannot invent an edge.
"""
from __future__ import annotations

from dataclasses import dataclass, field

MAX_DELTA = 0.75


@dataclass
class FlowAlignment:
    verdict: str = "no_data"      # accumulation / distribution / capitulation /
                                  # thin_demand / neutral / no_data
    score: float = 0.0            # -1..+1
    delta: float = 0.0            # composite adjustment, bounded
    evidence: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"verdict": self.verdict, "score": round(self.score, 3),
                "delta": round(self.delta, 3), "evidence": self.evidence,
                "details": self.details}


def assess(profile: dict, news: dict | None = None,
           market: dict | None = None) -> FlowAlignment:
    out = FlowAlignment()
    if not profile or not profile.get("available"):
        out.verdict = "no_data"
        out.evidence.append("volume profile unavailable")
        return out

    price_20d = float(profile.get("price_20d_pct") or 0.0)
    up_vol = float(profile.get("up_volume_pct") or 50.0)
    vol_trend = float(profile.get("vol_trend_20_50") or 0.0)
    vol_ratio = float(profile.get("vol_ratio") or 0.0)
    adl = float(profile.get("adl_slope") or 0.0)
    vcorr = float(profile.get("volume_price_corr") or 0.0)

    score = 0.0
    rising = price_20d > 1.0
    falling = price_20d < -1.0

    if rising and up_vol >= 55.0 and vol_trend >= 1.0:
        out.verdict = "accumulation"
        score += 0.6
        out.evidence.append(
            f"price +{price_20d:.1f}% with {up_vol:.0f}% of volume on up days "
            f"and volume trending {vol_trend:.2f}x — buyers are in the market")
    elif rising and up_vol < 45.0:
        out.verdict = "distribution"
        score -= 0.6
        out.evidence.append(
            f"price +{price_20d:.1f}% but only {up_vol:.0f}% of volume on up "
            "days — the rise is not being bought")
    elif falling and up_vol >= 55.0:
        out.verdict = "capitulation"
        score -= 0.5
        out.evidence.append(
            f"price {price_20d:.1f}% with heavy up-day volume — sellers in control")
    elif falling and up_vol < 45.0:
        out.verdict = "thin_demand"
        score -= 0.3
        out.evidence.append(
            f"price {price_20d:.1f}% on quiet volume — no buyer stepping in")
    else:
        out.verdict = "neutral"
        out.evidence.append("volume neither confirms nor contradicts the price")

    if adl > 0:
        score += 0.1
    elif adl < 0:
        score -= 0.1
    if vcorr > 0.3:
        score += 0.1
    elif vcorr < -0.3:
        score -= 0.1

    if news and news.get("headlines"):
        ns = float(news.get("score") or 0.0)
        if news.get("verdict") == "bullish":
            score += 0.3
            out.evidence.append(f"news tone bullish ({news['score']:+.2f})")
        elif news.get("verdict") == "bearish":
            score -= 0.3
            out.evidence.append(f"news tone bearish ({news['score']:+.2f})")
        else:
            out.evidence.append("news tone mixed")

    if market and market.get("available"):
        eq = (market.get("segments") or {}).get("Equities") or {}
        y, t = eq.get("yesterday_value"), eq.get("today_value")
        if y and t and t > y * 1.05:
            score += 0.1
            out.evidence.append("market-wide turnover above yesterday — broad participation")
        elif y and t and t < y * 0.95:
            score -= 0.1
            out.evidence.append("market-wide turnover below yesterday — participation thinning")

    out.score = max(-1.0, min(1.0, score))
    out.delta = round(out.score * MAX_DELTA, 3)
    out.details = {"price_20d_pct": price_20d, "up_volume_pct": up_vol,
                   "vol_trend": vol_trend, "vol_ratio": vol_ratio,
                   "adl_slope": adl, "volume_price_corr": vcorr}
    return out


def describe(alignment: FlowAlignment) -> str:
    return "; ".join(alignment.evidence) if alignment.evidence else "no flow data"
