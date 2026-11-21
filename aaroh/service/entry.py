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

    This is the single highest-value rule measured: refusing everything else
    took the paper result from −14.46% to +9.00% and the win rate from 38.7%
    to 58.3%. It is a refusal, not a prediction.
    """
    return flows_ep.assess_safe(flows_ep.volume_profile(window)) == "accumulation"


def regime_trending_only(window, thesis) -> bool:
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
