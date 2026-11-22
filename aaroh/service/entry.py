"""Entry predicates — the refusal layer, wired as a config switch.

A predicate is a function ``(window, thesis) -> bool``. ``paper.replay`` and
``PaperTracker.sync`` take one and simply decline the trade when it returns
False. Nothing about the score changes; the agent declines.

These live in ``service/`` rather than ``core/`` because they need the flow
endpoint, and ``core`` must not depend on ``endpoints``.
"""
from __future__ import annotations

from ..endpoints import flows as flows_ep


def flow_accumulation_only(window, thesis) -> bool:
    """Only act when price and volume agree — someone is actually buying.

    The highest-value rule in the system, and it is a refusal, not a
    prediction. Measured on one shared-capital book over 2023-11 to 2026-11
    (``run.py gate-attribution``):

        no gate          202 trades   -21.85%   PF 0.88
        flow only        107 trades    +4.52%   PF 1.27
        trending only    119 trades    -1.83%   PF 1.11
        both              80 trades    +4.45%   PF 1.31

    The flow rule supplies essentially all of the return; the regime rule adds
    none but improves quality. Both together still trail Nifty 50 (+30.42%).
    """
    return flows_ep.assess_safe(flows_ep.volume_profile(window)) == "accumulation"


def regime_trending_only(window, thesis) -> bool:
    """Only act when ADX and the moving averages agree a trend is present.

    Worth no return on its own (−1.83% vs −21.85% ungated, +4.45% vs +4.52%
    alongside the flow rule) but it cuts the trade count, lifts the win rate
    and shrinks the drawdown. It is a filter, not an edge.
    """
    from ..core import regime
    return regime.classify(thesis.indicators).kind == "trending"


def combine(*predicates):
    """All must agree."""
    def fn(window, thesis):
        return all(p(window, thesis) for p in predicates)
    return fn


def from_config(settings) -> object | None:
    """Build the configured predicate, or None if the layer is off."""
    flags = (settings.backtest or {})
    preds = []
    if flags.get("require_flow_accumulation"):
        preds.append(flow_accumulation_only)
    if flags.get("require_trending"):
        preds.append(regime_trending_only)
    if not preds:
        return None
    return combine(*preds) if len(preds) > 1 else preds[0]
