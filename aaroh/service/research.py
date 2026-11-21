"""Research before acting — the agent reads the evidence, then rules.

A human analyst does not buy because a number crossed a threshold. They read
the news, look at the chart, check whether anyone is actually buying, and then
make a call — and a large part of the job is being willing to say *nothing*.

This module builds the evidence pack (news, flows, fundamentals, quality,
regime, indicators), hands it to the model through the AI gateway, and gets
back a structured verdict. HOLD is an explicit, legitimate answer and is the
default when the model layer is unavailable.

The verdict is advisory to the deterministic thesis by default; the receipt
records it either way.

Run it: ``python run.py research RELIANCE.NS``
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from ..core import flow_score, portfolio, quality, regime, signal
from ..core.config import Settings
from ..endpoints import flows as flows_ep
from ..endpoints import market_data

SYSTEM = """You are a research analyst at a small fund. You are given an \
evidence pack on one Indian stock and nothing else. Decide BUY, SELL or HOLD.

Rules:
- HOLD is a valid and often correct answer. Most of the time the honest call is HOLD.
- Cite specific evidence. "Looks bullish" is not evidence.
- Separate what the price already shows from what you think happens next.
- If the price has already run and volume does not confirm it, say so.
- conviction is 0-100. Do not give 90+ unless the evidence is overwhelming.
- what_would_change_mind must be a falsifiable statement, not a hedge.
- Output JSON only, with EXACTLY these keys and no others:
  verdict, conviction, rationale, evidence_for, evidence_against,
  what_would_change_mind, news_tone
- Do not rename keys. Do not wrap the JSON in prose or code fences."""

from ..schemas.contract import SCHEMAS

SCHEMA = SCHEMAS["research_brief"]

# The model is free to paraphrase key names, so accept either the canonical
# or the common variant and normalise afterwards. Nothing is required: a
# missing field becomes the safe default in ``deliberate``.
PERMISSIVE = {
    "verdict": "str?", "decision": "str?", "recommendation": "str?", "call": "str?",
    "conviction": "int?", "conviction_score": "int?", "confidence": "int?",
    "rationale": "str?", "reasoning": "str?", "analysis": "str?", "note": "str?",
    "evidence_for": "list[str]?", "bull_case": "list[str]?",
    "evidence_against": "list[str]?", "bear_case": "list[str]?",
    "what_would_change_mind": "str?", "catalyst": "str?",
    "news_tone": "str?", "tone": "str?",
}


@dataclass
class ResearchBrief:
    symbol: str
    verdict: str = "HOLD"
    conviction: int = 0
    rationale: str = ""
    evidence_for: list[str] = field(default_factory=list)
    evidence_against: list[str] = field(default_factory=list)
    what_would_change_mind: str = ""
    news_tone: str = "unknown"
    flow_verdict: str | None = None
    regime: str | None = None
    quality_ok: bool | None = None
    sources: dict = field(default_factory=dict)
    model: str = "rule-based fallback"

    def as_dict(self) -> dict:
        d = {
            "symbol": self.symbol, "verdict": self.verdict,
            "conviction": self.conviction, "rationale": self.rationale,
            "evidence_for": self.evidence_for,
            "evidence_against": self.evidence_against,
            "what_would_change_mind": self.what_would_change_mind,
            "news_tone": self.news_tone, "flow_verdict": self.flow_verdict,
            "regime": self.regime, "quality_ok": self.quality_ok,
            "sources": self.sources, "model": self.model,
        }
        return d


def gather(symbol: str, settings: Settings | None = None,
           include_news: bool = True) -> dict:
    """The evidence pack. Everything a human would look at before a decision."""
    settings = settings or Settings.load()
    symbol = symbol.upper()
    limits = signal.RiskLimits.from_dict(settings.risk)

    df = market_data.to_frame(market_data.history(
        symbol, period=settings.market.get("period", "1y"),
        interval=settings.market.get("interval", "1d")))
    thesis = signal.build_thesis(symbol, df, limits, market_data.quote_meta(symbol))
    quality_report = quality.validate_series(symbol, df)
    regime_report = regime.classify(thesis.indicators)

    profile = flows_ep.volume_profile(df)
    news_items = market_data.news(symbol)[:10] if include_news else []
    sentiment = flows_ep.news_sentiment(news_items)
    flow = flow_score.assess(profile, sentiment, flows_ep.market_turnover())

    fund = None
    try:
        from ..endpoints import fundamentals as F
        fund = F.fetch(symbol)
    except Exception:
        fund = None

    return {
        "symbol": symbol,
        "price": thesis.price,
        "indicators": {k: v for k, v in thesis.indicators.items()},
        "thesis": {"direction": thesis.direction, "composite": thesis.composite,
                   "confidence": thesis.confidence, "reasons": thesis.reasons,
                   "contrarian": thesis.contrarian},
        "quality": quality_report.as_dict(),
        "regime": regime_report.as_dict(),
        "flow": flow.as_dict(),
        "news_tone": sentiment.get("verdict", "unknown"),
        "news": [{"title": n.get("title", ""), "published": n.get("published", "")}
                 for n in news_items],
        "fundamentals": ({"available": fund.get("available"),
                          "sales_growth": fund.get("sales_growth"),
                          "profit_growth": fund.get("profit_growth"),
                          "roe": fund.get("roe"),
                          "debt_to_reserves": fund.get("debt_to_reserves"),
                          "fii_trend": fund.get("fii_trend"),
                          "dii_trend": fund.get("dii_trend")}
                         if fund else {"available": False}),
        "market_turnover": "available" if flows_ep.market_turnover().get("available") else "unavailable",
    }


def deliberate(symbol: str, agents=None, settings: Settings | None = None,
               include_news: bool = True) -> ResearchBrief:
    """Read the evidence, then rule. Falls back to HOLD if no model."""
    settings = settings or Settings.load()
    pack = gather(symbol, settings, include_news=include_news)
    brief = ResearchBrief(
        symbol=pack["symbol"],
        flow_verdict=pack["flow"].get("verdict"),
        regime=pack["regime"].get("kind"),
        quality_ok=pack["quality"].get("ok"),
        sources={"news": len(pack["news"]), "indicators": len(pack["indicators"]),
                 "fundamentals": pack["fundamentals"].get("available")},
    )

    if agents is None:
        brief.verdict = "HOLD"
        brief.rationale = ("No model available. The deterministic flow verdict is "
                           f"'{brief.flow_verdict}' and the regime is '{brief.regime}', "
                           "but a verdict needs the research layer.")
        brief.news_tone = pack.get("news_tone", "unknown")
        return brief

    try:
        out = agents.brief(SYSTEM, json.dumps(pack, indent=2, default=str), PERMISSIVE)
        out = _alias(out)
        brief.verdict = str(out.get("verdict", "HOLD")).upper()
        if brief.verdict not in ("BUY", "SELL", "HOLD"):
            brief.verdict = "HOLD"
        brief.conviction = int(out.get("conviction") or 0)
        brief.rationale = str(out.get("rationale", ""))
        brief.evidence_for = list(out.get("evidence_for") or [])
        brief.evidence_against = list(out.get("evidence_against") or [])
        brief.what_would_change_mind = str(out.get("what_would_change_mind", ""))
        brief.news_tone = str(out.get("news_tone", "unknown"))
        brief.model = getattr(agents, "backend", "omniroute")
    except Exception as e:  # noqa: BLE001 — a dead model must not block a decision
        brief.verdict = "HOLD"
        brief.rationale = f"research layer unavailable ({type(e).__name__}); holding."
    return brief


# Models paraphrase field names. Normalise the common variants rather than
# discarding an otherwise good answer.
_ALIASES = {
    "decision": "verdict", "recommendation": "verdict", "call": "verdict",
    "reasoning": "rationale", "analysis": "rationale", "summary": "rationale",
    "conviction_score": "conviction", "confidence": "conviction",
    "bull_case": "evidence_for", "bear_case": "evidence_against",
    "catalyst": "what_would_change_mind",
    "tone": "news_tone",
}


def _alias(out: dict) -> dict:
    if not isinstance(out, dict):
        return {}
    res = dict(out)
    for old, new in _ALIASES.items():
        if new not in res and old in res:
            res[new] = res[old]
    for key in ("evidence_for", "evidence_against"):
        v = res.get(key)
        if isinstance(v, str):
            res[key] = [v]
    return res


def verdict_to_direction(verdict: str) -> str:
    return {"BUY": "BUY", "SELL": "SELL"}.get((verdict or "").upper(), "NEUTRAL")
