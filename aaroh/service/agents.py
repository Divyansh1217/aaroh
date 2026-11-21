"""Multi-agent reasoning layer.

Each agent is a role in the self-reasoning loop. The LLM backend runs them
through OmniRoute with task-based model routing; the rule-based backend
implements the same contract deterministically, so the system stays runnable
and testable when the router has no funded upstream.

The loop's job is not to think harder — it is to challenge the thesis,
verify the challenge against data, and revise. The deterministic scoring
layer stays untouched by any of this, which is what keeps it testable.
"""
from __future__ import annotations

import json

from ..models import (  # noqa: F401 — shared domain models
    Challenge,
    RiskAssessment,
    RiskLimits,
    Revision,
    Thesis,
    Verification,
)
from ..schemas.contract import SCHEMAS


def _context(thesis: Thesis, meta: dict | None = None, news_items: list | None = None) -> str:
    return json.dumps(
        {
            "symbol": thesis.symbol,
            "price": thesis.price,
            "direction": thesis.direction,
            "composite": thesis.composite,
            "confidence": round(thesis.confidence, 1),
            "entry": thesis.entry,
            "stop": thesis.stop,
            "target": thesis.target,
            "qty": thesis.qty,
            "indicators": {
                k: (round(v, 4) if isinstance(v, float) else v)
                for k, v in thesis.indicators.items()
            },
            "reasons": thesis.reasons,
            "contrarian": thesis.contrarian,
            "meta": meta or thesis.meta,
            "news_headlines": [n.get("title", "") for n in (news_items or [])][:8],
        },
        indent=2,
    )


# --------------------------------------------------------------------------
# LLM backend (OmniRoute)
# --------------------------------------------------------------------------

class LLMAgents:
    """Runs each role through the router, one task-routed model per role."""

    def __init__(self, client):
        self.client = client
        self.backend = "omniroute"

    def _ask(self, task: str, system: str, context: str, *, max_tokens: int = 500,
             schema: dict | None = None) -> dict:
        return self.client.complete_json(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": context},
            ],
            task=task,
            schema=SCHEMAS[task] if schema is None else schema,
            max_tokens=max_tokens,
        )

    def brief(self, system: str, context: str, schema: dict | None = None,
              max_tokens: int = 500) -> dict:
        """Free-form structured ruling over an arbitrary evidence pack."""
        return self._ask("research", system, context, max_tokens=max_tokens,
                         schema=schema)

    def research(self, thesis: Thesis, meta: dict | None = None, news_items: list | None = None) -> dict:
        obj = self._ask(
            "research",
            "You are the lead research analyst on an autonomous equity research engine. "
            "Reason about what the market is pricing in and what would change your mind. "
            "Reply with STRICT JSON only: {\"summary\": str, \"market_expectation\": str, "
            "\"key_questions\": [str], \"belief_revision\": str}. Do not invent data.",
            _context(thesis, meta, news_items),
        )
        return {
            "summary": obj.get("summary", ""),
            "market_expectation": obj.get("market_expectation", ""),
            "key_questions": obj.get("key_questions", []) or [],
            "belief_revision": obj.get("belief_revision", ""),
        }

    def fundamental(self, thesis: Thesis, meta: dict | None = None, key_stats: dict | None = None) -> dict:
        obj = self._ask(
            "fundamental",
            "You are the fundamental analyst. Use only the data provided; if fundamentals "
            "are missing, say so explicitly rather than inventing numbers. "
            "Reply with STRICT JSON only: {\"verdict\": str, \"strengths\": [str], "
            "\"weaknesses\": [str], \"note\": str}.",
            _context(thesis, meta) + "\n\nkey_stats: " + json.dumps(key_stats or {}),
        )
        return {
            "verdict": obj.get("verdict", ""),
            "strengths": obj.get("strengths", []) or [],
            "weaknesses": obj.get("weaknesses", []) or [],
            "note": obj.get("note", ""),
        }

    def technical(self, thesis: Thesis) -> dict:
        obj = self._ask(
            "technical",
            "You are the technical analyst. Interpret the indicator block. "
            "Reply with STRICT JSON only: {\"trend\": str, \"momentum\": str, "
            "\"volatility\": str, \"levels\": [str]}.",
            _context(thesis),
            max_tokens=450,
        )
        return {
            "trend": obj.get("trend", ""),
            "momentum": obj.get("momentum", ""),
            "volatility": obj.get("volatility", ""),
            "levels": obj.get("levels", []) or [],
        }

    def contrarian(self, thesis: Thesis) -> Challenge:
        obj = self._ask(
            "contrarian",
            "You are the contrarian analyst. Argue AGAINST the thesis using the data "
            "provided. Each point must cite evidence. Do not invent facts. "
            "Reply with STRICT JSON only: {\"points\": [{\"claim\": str, \"evidence\": str}], "
            "\"severity\": float between 0 and 1}.",
            _context(thesis),
        )
        raw = obj.get("points", []) or []
        points = []
        evidence = {}
        for p in raw:
            if isinstance(p, dict) and p.get("claim"):
                claim = str(p["claim"])
                points.append(claim)
                evidence[claim] = str(p.get("evidence", ""))
        return Challenge(points=points, severity=float(obj.get("severity", 0.0) or 0.0), evidence=evidence)

    def verifier(self, thesis: Thesis, challenge: Challenge) -> list[Verification]:
        obj = self._ask(
            "verifier",
            "You are the verification analyst. For each challenge claim, check it against "
            "the provided indicator data and mark it verified, refuted or unverifiable. "
            "Never invent data. Reply with STRICT JSON only: "
            "{\"verifications\": [{\"claim\": str, \"status\": \"verified|refuted|unverifiable\", "
            "\"detail\": str}]}.",
            _context(thesis)
            + "\n\nCHALLENGE CLAIMS:\n"
            + json.dumps(challenge.points, indent=2),
        )
        out = []
        for v in obj.get("verifications", []) or []:
            if isinstance(v, dict) and v.get("claim"):
                out.append(
                    Verification(
                        claim=str(v["claim"]),
                        status=str(v.get("status", "unverifiable")),
                        detail=str(v.get("detail", "")),
                    )
                )
        return out

    def risk(self, thesis: Thesis, limits: RiskLimits) -> RiskAssessment:
        obj = self._ask(
            "risk",
            "You are the risk analyst. Evaluate the downside of this thesis against the "
            "risk limits. Reply with STRICT JSON only: {\"verdict\": \"accept|reduce|reject\", "
            "\"risk_reward\": float|null, \"max_drawdown_pct\": float|null, "
            "\"concerns\": [str], \"detail\": str}.",
            _context(thesis) + "\n\nrisk_limits: " + json.dumps(limits.__dict__),
            max_tokens=450,
        )
        return RiskAssessment(
            verdict=str(obj.get("verdict", "accept")),
            risk_reward=obj.get("risk_reward"),
            max_drawdown_pct=obj.get("max_drawdown_pct"),
            concerns=obj.get("concerns", []) or [],
            detail=str(obj.get("detail", "")),
        )

    def revise(
        self,
        thesis: Thesis,
        challenge: Challenge,
        verifications: list[Verification],
        risk_assessment: RiskAssessment,
    ) -> Revision:
        obj = self._ask(
            "synthesis",
            "You are the synthesis analyst. Revise the thesis in light of the challenge, "
            "its verification and the risk assessment. Be decisive and prefer the data "
            "over the original thesis. Reply with STRICT JSON only: "
            "{\"direction\": \"BUY|SELL|NEUTRAL\", \"composite_delta\": float, "
            "\"confidence_delta\": float, \"rationale\": str, \"add_reasons\": [str], "
            "\"add_contrarian\": [str], \"drop_contrarian\": [str]}.",
            _context(thesis)
            + "\n\nCHALLENGE:\n"
            + json.dumps(challenge.points, indent=2)
            + "\n\nVERIFICATIONS:\n"
            + json.dumps([v.__dict__ for v in verifications], indent=2)
            + "\n\nRISK:\n"
            + json.dumps(risk_assessment.__dict__, indent=2),
            max_tokens=600,
        )
        return Revision(
            direction=obj.get("direction"),
            composite_delta=float(obj.get("composite_delta", 0.0) or 0.0),
            confidence_delta=float(obj.get("confidence_delta", 0.0) or 0.0),
            rationale=str(obj.get("rationale", "")),
            add_reasons=obj.get("add_reasons", []) or [],
            add_contrarian=obj.get("add_contrarian", []) or [],
            drop_contrarian=obj.get("drop_contrarian", []) or [],
        )


# --------------------------------------------------------------------------
# Rule-based backend (no LLM required)
# --------------------------------------------------------------------------

_BEAR_WORDS = ("overbought", "pullback", "distribution", "downturn", "below", "weak", "fall", "drop", "bear")
_BULL_WORDS = ("oversold", "bounce", "above", "rising", "strength", "momentum", "bull", "breakout")


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


def _is_bearish(claim: str) -> bool:
    c = claim.lower()
    return any(w in c for w in _BEAR_WORDS)


def _is_bullish(claim: str) -> bool:
    c = claim.lower()
    return any(w in c for w in _BULL_WORDS)


class RuleBasedAgents:
    """Deterministic stand-in for every role, same contract as LLMAgents.

    It is not a toy: the contrarian and verifier roles encode real checks
    against the indicator block, so the loop still produces an honest,
    data-grounded revision when no model is available.
    """

    backend = "rule-based"

    def brief(self, system: str, context: str, schema: dict | None = None,
              max_tokens: int = 200) -> dict:
        """No model: the honest ruling is HOLD, with the reason attached."""
        return {"verdict": "HOLD", "conviction": 0,
                "rationale": "no model available — holding by default",
                "evidence_for": [], "evidence_against": [],
                "what_would_change_mind": "a working research layer",
                "news_tone": "unknown"}

    def research(self, thesis: Thesis, meta: dict | None = None, news_items: list | None = None) -> dict:
        i = thesis.indicators
        trend = "up" if thesis.price > i.get("sma50", thesis.price) else "down"
        return {
            "summary": (
                f"{thesis.symbol} scores {thesis.composite:+.1f} ({thesis.direction}) at "
                f"{thesis.price:.2f}; short-term trend is {trend}."
            ),
            "market_expectation": (
                "Priced for continuation of the current trend."
                if thesis.direction != "NEUTRAL"
                else "No clear trend; the market is pricing a range."
            ),
            "key_questions": [
                "Is volume confirming the move?",
                "Is price above or below the 200-day average?",
                "What sector or macro news could invalidate the thesis?",
            ],
            "belief_revision": "None — deterministic layer only.",
            "news": [n.get("title", "") for n in (news_items or [])][:5],
        }

    def fundamental(self, thesis: Thesis, meta: dict | None = None, key_stats: dict | None = None) -> dict:
        m = meta or thesis.meta
        return {
            "verdict": "unavailable",
            "strengths": [],
            "weaknesses": [],
            "note": (
                "Yahoo quoteSummary is blocked from this network (401 invalid crumb); "
                "fundamental metrics are limited to quote metadata. No numbers invented."
            ),
            "meta": {k: m.get(k) for k in ("longName", "currency", "exchangeName", "fiftyTwoWeekHigh", "fiftyTwoWeekLow")},
            "key_stats": key_stats or {},
        }

    def technical(self, thesis: Thesis) -> dict:
        i = thesis.indicators
        return {
            "trend": (
                f"price {thesis.price:.2f} vs SMA20 {i.get('sma20', 0):.2f} / "
                f"SMA50 {i.get('sma50', 0):.2f} / SMA200 {i.get('sma200')}"
            ),
            "momentum": f"RSI14 {i.get('rsi14', 0):.1f}, MACD histogram {i.get('macd_hist', 0):.3f}",
            "volatility": f"annualised {i.get('ann_vol_pct', 0):.1f}%, ATR14 {i.get('atr14', 0):.2f}",
            "levels": [
                f"upper Bollinger {i.get('bb_upper', 0):.2f}",
                f"lower Bollinger {i.get('bb_lower', 0):.2f}",
                f"volume {i.get('vol_ratio', 1):.2f}x 20-day average",
            ],
        }

    def contrarian(self, thesis: Thesis) -> Challenge:
        i = thesis.indicators
        existing = {_norm(c) for c in thesis.contrarian}
        candidates: list[str] = []
        if i.get("rsi14", 0) > 70:
            candidates.append(
                f"RSI {i['rsi14']:.1f} is overbought — a pullback would invalidate the long thesis"
            )
        if i.get("vol_ratio", 1.0) < 0.8:
            candidates.append(
                f"Volume is only {i['vol_ratio']:.2f}x the 20-day average — the move lacks participation"
            )
        if i.get("bb_pct", 0.5) > 0.95:
            candidates.append("Price is pinned to the upper Bollinger band — stretched short-term")
        if i.get("ann_vol_pct", 0) > 50:
            candidates.append(
                f"Annualised volatility {i['ann_vol_pct']:.0f}% is high — the stop may be too tight"
            )
        hi = thesis.meta.get("fiftyTwoWeekHigh")
        if hi and thesis.price > 0.92 * hi:
            candidates.append(
                f"Price is within 8% of its 52-week high ({hi:.2f}) — limited upside, crowded long"
            )
        # Only challenge with what the thesis has not already priced in.
        new = [c for c in candidates if _norm(c) not in existing]
        return Challenge(points=new, severity=min(1.0, len(new) / 3.0))

    def verifier(self, thesis: Thesis, challenge: Challenge) -> list[Verification]:
        i = thesis.indicators
        out: list[Verification] = []
        for claim in challenge.points:
            c = claim.lower()
            if "overbought" in c or "rsi" in c:
                rsi = i.get("rsi14", 0)
                ok = rsi > 70
                out.append(Verification(claim, "verified" if ok else "refuted", f"RSI14 is {rsi:.1f}"))
            elif "volume" in c:
                vr = i.get("vol_ratio", 1.0)
                out.append(Verification(claim, "verified" if vr < 0.8 else "refuted", f"volume ratio is {vr:.2f}x"))
            elif "bollinger" in c or "upper band" in c:
                bb = i.get("bb_pct", 0.5)
                out.append(Verification(claim, "verified" if bb > 0.95 else "refuted", f"bollinger position is {bb:.2f}"))
            elif "volatility" in c:
                av = i.get("ann_vol_pct", 0)
                out.append(Verification(claim, "verified" if av > 50 else "refuted", f"annualised volatility is {av:.1f}%"))
            elif "52-week" in c or "52 week" in c:
                hi = thesis.meta.get("fiftyTwoWeekHigh")
                if hi:
                    out.append(
                        Verification(claim, "verified" if thesis.price > 0.92 * hi else "refuted",
                                     f"price {thesis.price:.2f} vs 52w high {hi:.2f}")
                    )
                else:
                    out.append(Verification(claim, "unverifiable", "no 52-week high in metadata"))
            elif "sma200" in c or "long-term" in c or "200-day" in c:
                s200 = i.get("sma200")
                if s200:
                    out.append(Verification(claim, "verified" if thesis.price < s200 else "refuted",
                                            f"price {thesis.price:.2f} vs SMA200 {s200:.2f}"))
                else:
                    out.append(Verification(claim, "unverifiable", "not enough history for SMA200"))
            else:
                out.append(Verification(claim, "unverifiable", "no rule maps this claim to the data"))
        return out

    def risk(self, thesis: Thesis, limits: RiskLimits) -> RiskAssessment:
        i = thesis.indicators
        rr = None
        if thesis.entry and thesis.stop and thesis.target:
            risk = abs(thesis.entry - thesis.stop)
            rr = round(abs(thesis.target - thesis.entry) / risk, 2) if risk else None
        mdd = i.get("max_drawdown_1y")
        av = i.get("ann_vol_pct", 0.0)
        concerns: list[str] = []
        if av > limits.max_ann_vol_pct:
            concerns.append(f"annualised volatility {av:.0f}% exceeds the {limits.max_ann_vol_pct:.0f}% limit")
        if rr is not None and rr < 1.5:
            concerns.append(f"reward/risk {rr} is below 1.5")
        if mdd is not None and mdd < -0.35:
            concerns.append(f"1-year max drawdown {mdd * 100:.0f}% is severe")
        if av > limits.max_ann_vol_pct or (rr is not None and rr < 1.0):
            verdict = "reject"
        elif concerns:
            verdict = "reduce"
        else:
            verdict = "accept"
        return RiskAssessment(
            verdict=verdict,
            risk_reward=rr,
            max_drawdown_pct=round(mdd * 100, 2) if mdd is not None else None,
            concerns=concerns,
            detail="; ".join(concerns) if concerns else "risk within limits",
        )

    def revise(
        self,
        thesis: Thesis,
        challenge: Challenge,
        verifications: list[Verification],
        risk_assessment: RiskAssessment,
    ) -> Revision:
        rev = Revision()
        existing = {_norm(c) for c in thesis.contrarian}
        added: set[str] = set()
        for v in verifications:
            if v.status == "refuted":
                if _norm(v.claim) in existing:
                    rev.drop_contrarian.append(v.claim)
                else:
                    rev.add_reasons.append(f"Bear case refuted by data: {v.claim} ({v.detail})")
                    rev.composite_delta += 0.25
            elif v.status == "verified":
                if _norm(v.claim) in existing or _norm(v.claim) in added:
                    continue
                if thesis.direction == "BUY" and _is_bearish(v.claim):
                    rev.composite_delta -= 0.5
                elif thesis.direction == "SELL" and _is_bullish(v.claim):
                    rev.composite_delta += 0.5
                rev.add_contrarian.append(v.claim)
                added.add(_norm(v.claim))
            # unverifiable: not evidence — neither added nor dropped

        if risk_assessment.verdict == "reduce":
            rev.composite_delta += -0.25 if thesis.direction == "BUY" else 0.25
            rev.add_contrarian.append(
                "Risk assessment says reduce size — " + "; ".join(risk_assessment.concerns)
            )
        elif risk_assessment.verdict == "reject":
            rev.direction = "NEUTRAL"
            rev.rationale = "Risk constraints violated: " + "; ".join(risk_assessment.concerns)

        if rev.rationale == "" and rev.composite_delta == 0.0:
            rev.rationale = "Challenge produced no data-verified reason to change the thesis."
        return rev


class ResilientAgents:
    """LLM agents that fall back to the deterministic backend per call.

    A run must always produce a decision. If the router dies mid-loop the
    remaining agents run on the rule-based backend and the run is flagged as
    degraded, rather than losing the whole analysis.
    """

    def __init__(self, llm, fallback=None):
        self._llm = llm
        self._fallback = fallback or RuleBasedAgents()
        self.backend = "omniroute"
        self.degraded = False
        self.failures: list[str] = []

    @property
    def models_used(self):
        return list(getattr(self._llm, "models_used", []) or [])

    def _run(self, name, *a, **kw):
        try:
            return getattr(self._llm, name)(*a, **kw)
        except Exception as e:  # noqa: BLE001 — any failure must degrade, not crash
            self.degraded = True
            self.failures.append(f"{name}: {type(e).__name__}: {e}")
            return getattr(self._fallback, name)(*a, **kw)

    def research(self, *a, **kw):
        return self._run("research", *a, **kw)

    def brief(self, *a, **kw):
        return self._run("brief", *a, **kw)

    def fundamental(self, *a, **kw):
        return self._run("fundamental", *a, **kw)

    def technical(self, *a, **kw):
        return self._run("technical", *a, **kw)

    def contrarian(self, *a, **kw):
        return self._run("contrarian", *a, **kw)

    def verifier(self, *a, **kw):
        return self._run("verifier", *a, **kw)

    def risk(self, *a, **kw):
        return self._run("risk", *a, **kw)

    def revise(self, *a, **kw):
        return self._run("revise", *a, **kw)


def make_agents(client=None):
    """Prefer the router; fall back to the deterministic backend."""
    if client is None:
        return RuleBasedAgents()
    return ResilientAgents(LLMAgents(client))
