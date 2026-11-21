"""Deterministic scoring layer.

This layer never predicts a price. It scores evidence on a -5..+5 scale,
attaches an ATR-defined stop/target, and exposes an objective ``decision_score``
the reasoning loop can maximise.

Keep this module free of any LLM dependency: the quant output must stay
testable and reproducible.
"""
from __future__ import annotations

from . import indicators as ind
from .flow_score import FlowAlignment


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


from ..models import RiskLimits, Revision, Thesis  # noqa: F401 — shared domain models




def compute_indicators(df) -> dict:
    close, vol = df["close"], df["volume"]
    line, sig, hist = ind.macd(close)
    mid, up, lo = ind.bollinger(close)
    atr_v = float(ind.atr(df, 14).iloc[-1])
    price = float(close.iloc[-1])
    sma20 = float(ind.sma(close, 20).iloc[-1])
    sma50 = float(ind.sma(close, 50).iloc[-1])
    sma200 = float(ind.sma(close, 200).iloc[-1]) if len(close) >= 200 else None
    rsi_v = float(ind.rsi(close, 14).iloc[-1])
    vol_sma = float(ind.sma(vol, 20).iloc[-1])
    adx_v, plus_di_v, minus_di_v = ind.adx(df, 14)
    bw = ind.bollinger_bandwidth(close)
    return {
        "price": price,
        "sma20": sma20,
        "sma50": sma50,
        "sma200": sma200,
        "rsi14": rsi_v,
        "macd_line": float(line.iloc[-1]),
        "macd_signal": float(sig.iloc[-1]),
        "macd_hist": float(hist.iloc[-1]),
        "atr14": atr_v,
        "atr_pct": atr_v / price * 100 if price else None,
        "bb_mid": float(mid.iloc[-1]),
        "bb_upper": float(up.iloc[-1]),
        "bb_lower": float(lo.iloc[-1]),
        "bb_pct": float((price - float(lo.iloc[-1])) / (float(up.iloc[-1]) - float(lo.iloc[-1])))
        if (float(up.iloc[-1]) - float(lo.iloc[-1])) > 0
        else 0.5,
        "vol_ratio": float(vol.iloc[-1] / vol_sma) if vol_sma else 1.0,
        "rsi7": float(ind.rsi(close, 7).iloc[-1]),
        "adx": float(adx_v.iloc[-1]) if len(adx_v) and adx_v.iloc[-1] == adx_v.iloc[-1] else None,
        "plus_di": float(plus_di_v.iloc[-1]) if len(plus_di_v) and plus_di_v.iloc[-1] == plus_di_v.iloc[-1] else None,
        "minus_di": float(minus_di_v.iloc[-1]) if len(minus_di_v) and minus_di_v.iloc[-1] == minus_di_v.iloc[-1] else None,
        "bb_bandwidth": float(bw.iloc[-1]) if len(bw) and bw.iloc[-1] == bw.iloc[-1] else None,
        "mom_10": float(close.iloc[-1] / close.iloc[-min(11, len(close))] - 1) * 100,
        "mom_20": float(close.iloc[-1] / close.iloc[-min(21, len(close))] - 1) * 100,
        "max_drawdown_1y": ind.max_drawdown(close),
        "ann_vol_pct": ind.annualized_vol(close) * 100,
        "ret_1m_pct": float(close.iloc[-1] / close.iloc[-min(21, len(close))] - 1) * 100,
        "ret_3m_pct": float(close.iloc[-1] / close.iloc[-min(63, len(close))] - 1) * 100,
    }


def score(indicators: dict) -> tuple[float, list[str], list[str]]:
    """Return (composite -5..+5, reasons, contrarian points)."""
    price = indicators["price"]
    reasons: list[str] = []
    contrarian: list[str] = []
    s = 0.0

    # --- Trend (max 2) ---
    sma20, sma50 = indicators["sma20"], indicators["sma50"]
    sma200 = indicators.get("sma200")
    if price > sma20 > sma50:
        s += 2
        reasons.append(f"Price {price:.2f} above rising SMA20 ({sma20:.2f}) and SMA50 ({sma50:.2f})")
    elif price > sma50:
        s += 1
        reasons.append(f"Price above SMA50 ({sma50:.2f})")
    elif price < sma20 < sma50:
        s -= 2
        reasons.append(f"Price {price:.2f} below falling SMA20 ({sma20:.2f}) and SMA50 ({sma50:.2f})")
    elif price < sma50:
        s -= 1
        reasons.append(f"Price below SMA50 ({sma50:.2f})")
    if sma200:
        if price > sma200:
            reasons.append(f"Above SMA200 ({sma200:.2f}) — long-term trend intact")
        else:
            s -= 0.5
            contrarian.append(f"Below SMA200 ({sma200:.2f}) — long-term trend still down")

    # --- Momentum (max 2) ---
    rsi_v = indicators["rsi14"]
    hist = indicators["macd_hist"]
    if rsi_v > 60 and hist > 0:
        s += 2
        reasons.append(f"RSI {rsi_v:.1f} with positive MACD histogram — momentum confirmed")
    elif rsi_v > 55 and hist > 0:
        s += 1
        reasons.append(f"RSI {rsi_v:.1f}, MACD histogram positive")
    elif rsi_v < 40 and hist < 0:
        s -= 2
        reasons.append(f"RSI {rsi_v:.1f} with negative MACD histogram — momentum weak")
    elif rsi_v < 45 and hist < 0:
        s -= 1
        reasons.append(f"RSI {rsi_v:.1f}, MACD histogram negative")
    if rsi_v > 75:
        contrarian.append(f"RSI {rsi_v:.1f} is overbought — pullback risk")
    elif rsi_v < 25:
        contrarian.append(f"RSI {rsi_v:.1f} is oversold — bounce risk for shorts")

    # --- Volume (max 1) ---
    vr = indicators["vol_ratio"]
    if vr > 1.5 and hist > 0:
        s += 1
        reasons.append(f"Volume {vr:.1f}x 20-day average confirms interest")
    elif vr > 1.5 and hist < 0:
        s -= 1
        contrarian.append(f"Volume {vr:.1f}x average on weakness — distribution")
    elif vr < 0.6:
        contrarian.append(f"Volume only {vr:.1f}x average — move lacks participation")

    # --- Volatility / risk penalty (max -1) ---
    av = indicators["ann_vol_pct"]
    if av > 60:
        s -= 1
        contrarian.append(f"Annualised volatility {av:.0f}% is extreme — size down")
    elif av > 40:
        s -= 0.5
        contrarian.append(f"Annualised volatility {av:.0f}% is elevated")

    return _clamp(s, -5.0, 5.0), reasons, contrarian


def _direction_for(composite: float) -> str:
    if composite >= 3:
        return "BUY"
    if composite <= -3:
        return "SELL"
    return "NEUTRAL"


def _apply_risk(t: Thesis, limits: RiskLimits) -> None:
    """Attach entry/stop/target/qty from ATR, only when there is a real edge."""
    if t.direction == "NEUTRAL":
        return
    i = t.indicators
    atr = i.get("atr14") or 0.0
    entry = i["price"]
    if t.direction == "BUY":
        stop = entry - limits.atr_stop_mult * atr
        target = entry + limits.reward_risk * (entry - stop)
    else:
        stop = entry + limits.atr_stop_mult * atr
        target = entry - limits.reward_risk * (stop - entry)
    risk_amount = abs(entry - stop)
    qty = (limits.capital * limits.risk_per_trade_pct / 100) / risk_amount if risk_amount > 0 else 0
    max_qty = (limits.capital * limits.max_position_pct / 100) / entry if entry else 0
    qty = min(qty, max_qty)
    t.entry, t.stop, t.target = round(entry, 2), round(stop, 2), round(target, 2)
    # Shares are whole and the cap is a ceiling: floor, never round. round() on
    # 295.5 gives 296, which is over max_position_pct — the position the plan
    # reports then violates the very limit it was sized against.
    t.qty = int(qty)
    t.risk_rupees = round(t.qty * risk_amount, 2)


def _deterministic_rationale(t: Thesis) -> str:
    """Plain-language investment rationale, composed without an LLM.

    This is the sentence a person reads to decide whether the trade makes
    sense — the evidence, the plan, and what would prove it wrong.
    """
    if t.direction == "NEUTRAL":
        head = (
            f"Aaroh scores {t.symbol} {t.composite:+.1f} out of 5 — not enough "
            "evidence to take a side, so the default is to stay out."
        )
    elif t.direction == "BUY":
        head = f"Aaroh scores {t.symbol} {t.composite:+.1f} out of 5, a buy setup."
    else:
        head = f"Aaroh scores {t.symbol} {t.composite:+.1f} out of 5, a sell/avoid setup."

    plan = ""
    if t.entry and t.stop and t.qty:
        plan = (
            f" At {t.entry:.2f} the plan is {t.qty:.0f} shares with a {t.stop:.2f} "
            f"stop and a {t.target:.2f} target, risking about ₹{t.risk_rupees:,.0f}."
        )
    why = "; ".join(t.reasons[:3]) if t.reasons else "no scored evidence"
    bear = "; ".join(t.contrarian[:2]) if t.contrarian else "nothing material"
    return f"{head}{plan} Why: {why}. What would prove us wrong: {bear}."


def build_thesis(
    symbol: str,
    df,
    limits: RiskLimits | None = None,
    meta: dict | None = None,
    flows=None,
) -> Thesis:
    limits = limits or RiskLimits()
    i = compute_indicators(df)
    composite, reasons, contrarian = score(i)
    flow = flows or FlowAlignment()
    if flow.delta:
        composite = max(-5.0, min(5.0, composite + flow.delta))
        head = flow.evidence[0] if flow.evidence else flow.verdict
        (reasons if flow.delta > 0 else contrarian).append(f"flow: {head}")
    t = Thesis(
        symbol=symbol,
        price=i["price"],
        direction=_direction_for(composite),
        confidence=min(100.0, abs(composite) / 5 * 100),
        composite=composite,
        reasons=reasons,
        contrarian=contrarian,
        indicators=i,
        meta=meta or {},
    )
    t.evidence = {"flow": {"verdict": flow.verdict, "delta": flow.delta,
                           "evidence": flow.evidence, **flow.details}}
    _apply_risk(t, limits)
    t.rationale = _deterministic_rationale(t)
    return t


def decision_score(thesis: "Thesis") -> float:
    """Objective quality of a decision, 0..1. Higher is better.

    See :func:`decision_score_from_dict` for the rationale.
    """
    return decision_score_from_dict(thesis.as_dict())


def decision_score_from_dict(d: dict) -> float:
    """Same score, computed from a plain dict.

    This is the loop's stopping criterion, so it must reward a *calibrated*
    decision rather than raw confidence. A thesis that acknowledges its bear
    case is better than one that ignores it — provided the bear case survived
    verification, which is the verifier's job.

    Components:
      conviction      |composite| / 5        — how strong the evidence is
      support         min(1, reasons / 3)    — how much evidence backs it
      risk_awareness  min(1, contrarian / 2) — whether the downside is priced in

    Volatility and position sizing are handled by the risk agent, which can
    force a reject; they are deliberately not mixed into this score.
    """
    conviction = abs(float(d.get("composite") or 0.0)) / 5.0
    support = min(1.0, len(d.get("reasons") or []) / 3.0)
    risk_awareness = min(1.0, len(d.get("contrarian") or []) / 2.0)
    return round(
        _clamp(0.45 * conviction + 0.25 * support + 0.30 * risk_awareness, 0.0, 1.0),
        4,
    )


def apply_revision(
    thesis: Thesis, rev: Revision, limits: RiskLimits | None = None
) -> Thesis:
    """Return a new Thesis with a reasoned revision applied."""
    limits = limits or RiskLimits()
    composite = _clamp(thesis.composite + rev.composite_delta, -5.0, 5.0)
    direction = rev.direction or _direction_for(composite)

    reasons = list(thesis.reasons) + list(rev.add_reasons)
    dropped = {_norm(d) for d in rev.drop_contrarian}
    contrarian = [c for c in thesis.contrarian if _norm(c) not in dropped]
    contrarian += list(rev.add_contrarian)

    confidence = _clamp(abs(composite) / 5 * 100 + rev.confidence_delta, 0.0, 100.0)

    new = Thesis(
        symbol=thesis.symbol,
        price=thesis.price,
        direction=direction,
        confidence=confidence,
        composite=composite,
        reasons=reasons,
        contrarian=contrarian,
        rationale=rev.rationale or thesis.rationale,
        indicators=thesis.indicators,
        meta=thesis.meta,
    )
    _apply_risk(new, limits)
    return new
