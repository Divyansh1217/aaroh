"""When should we NOT buy? Attribute the losses to entry conditions.

The question the reasoning layer cannot answer is *timing* — no predictor we
have carries a positive expected value. But "do not buy" is a much easier
problem than "buy", and it is the one an agent is actually good at: recognising
that a setup has deteriorated.

This module replays the paper history recording the condition at every entry,
then asks: **if we had refused to trade whenever condition X held, what would
the result have been?** The answer tells you which refusals are worth having.
"""
from __future__ import annotations

from ..core import paper, regime
from ..endpoints import flows as flows_ep


def context(fetch_fund=None):
    """Build a context_fn for ``paper.replay``."""
    def fn(window, thesis):
        ind = thesis.indicators or {}
        c = {
            "regime": regime.classify(ind).kind,
            "rsi14": ind.get("rsi14"),
            "vol_ratio": ind.get("vol_ratio"),
            "ann_vol_pct": ind.get("ann_vol_pct"),
        }
        try:
            prof = flows_ep.volume_profile(window)
            c["flow"] = flows_ep.assess_safe(prof)
        except Exception:
            c["flow"] = None
        if fetch_fund is not None:
            try:
                c["fundamental"] = fetch_fund(thesis.symbol)
            except Exception:
                c["fundamental"] = None
        return c
    return fn


FILTERS = {
    "regime not trending":
        lambda c: c.get("regime") != "trending",
    "flow not accumulation":
        lambda c: c.get("flow") not in (None, "accumulation"),
    "flow distribution/capitulation":
        lambda c: c.get("flow") in ("distribution", "capitulation"),
    "RSI overbought (>70)":
        lambda c: (c.get("rsi14") or 0) > 70,
    "volume below average":
        lambda c: (c.get("vol_ratio") or 0) < 1.0,
    "high volatility (>40%)":
        lambda c: (c.get("ann_vol_pct") or 0) > 40.0,
}


def analyse(symbols, fetch_df, limits, config, fetch_fund=None) -> dict:
    trades = []
    for sym in symbols:
        df = fetch_df(sym)
        if df is None or len(df) < 260:
            continue
        r = paper.replay(sym, df, limits, config, context_fn=context(fetch_fund))
        for t in r.get("trade_list", []):
            if t.get("context"):
                t["context"]["symbol"] = sym
                trades.append(t)

    if not trades:
        return {"available": False, "reason": "no trades with context"}

    total_n = len(trades)
    total_pnl = sum(t["pnl_rupees"] for t in trades)
    wins = [t for t in trades if t["pnl_rupees"] > 0]

    out = []
    for name, pred in FILTERS.items():
        skipped = [t for t in trades if pred(t["context"])]
        kept = [t for t in trades if not pred(t["context"])]
        s_pnl = sum(t["pnl_rupees"] for t in skipped)
        k_pnl = sum(t["pnl_rupees"] for t in kept)
        k_wins = [t for t in kept if t["pnl_rupees"] > 0]
        out.append({
            "filter": name,
            "skipped": len(skipped),
            "kept": len(kept),
            "skipped_pnl": round(s_pnl, 0),
            "kept_pnl": round(k_pnl, 0),
            "kept_win_rate": round(len(k_wins) / len(kept) * 100, 1) if kept else None,
            "kept_return_pct": round(k_pnl / config.capital * 100, 2),
            "improvement": round(k_pnl - total_pnl, 0),
        })
    out.sort(key=lambda r: -r["improvement"])
    return {
        "available": True,
        "trades": total_n,
        "base_pnl": round(total_pnl, 0),
        "base_win_rate": round(len(wins) / total_n * 100, 1),
        "base_return_pct": round(total_pnl / config.capital * 100, 2),
        "filters": out,
    }
