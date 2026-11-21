"""Why is the strategy making or losing money? Evidence, not opinion.

Three questions, answered from data:

1. **Does the score predict?** Information coefficient between the composite at
   bar *i* and the forward return at *i+h*. Near zero or negative means the
   score has no edge — or an inverted one.
2. **What is the score made of?** Correlation against trailing returns. A high
   number means the "signal" is really just "the stock already went up".
3. **Where does the money go?** Win rate, realised payoff, exit mix, and costs
   separated from gross P&L.

Run it: ``python run.py diagnose``.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..core import metrics, paper, regime
from ..core.signal import RiskLimits, build_thesis, decision_score


def information_coefficient(df: pd.DataFrame, limits: RiskLimits,
                           horizon: int = 20, step: int = 2) -> dict:
    comps, fwd = [], []
    for i in range(200, len(df) - horizon, step):
        comps.append(build_thesis("X", df.iloc[:i + 1], limits).composite)
        fwd.append(float(df["close"].iloc[i + horizon] / df["close"].iloc[i] - 1))
    if len(comps) < 10:
        return {"n": len(comps), "pearson": None, "spearman": None, "verdict": "too short"}
    pear = float(np.corrcoef(comps, fwd)[0, 1])
    spear = float(pd.Series(comps).corr(pd.Series(fwd), method="spearman"))
    verdict = "predicts" if spear > 0.08 else ("inverted" if spear < -0.08 else "no signal")
    return {"n": len(comps), "pearson": round(pear, 3),
            "spearman": round(spear, 3), "verdict": verdict}


def score_vs_trailing(df: pd.DataFrame, limits: RiskLimits, step: int = 2) -> dict:
    comps, r20, r60 = [], [], []
    for i in range(200, len(df) - 20, step):
        w = df.iloc[:i + 1]
        comps.append(build_thesis("X", w, limits).composite)
        r20.append(float(w["close"].iloc[-1] / w["close"].iloc[-21] - 1))
        r60.append(float(w["close"].iloc[-1] / w["close"].iloc[-61] - 1))
    c20 = round(float(pd.Series(comps).corr(pd.Series(r20))), 3)
    c60 = round(float(pd.Series(comps).corr(pd.Series(r60))), 3)
    return {
        "corr_composite_vs_20d": c20,
        "corr_composite_vs_60d": c60,
        "reading": ("the score is a proxy for how much the stock has already "
                    "risen" if c20 > 0.5 else "the score is not a pure trailing-return proxy"),
    }


def trade_shape(replay_result: dict) -> dict:
    tr = replay_result.get("trade_list") or []
    if not tr:
        return {"trades": 0}
    wins = [t for t in tr if t["pnl_rupees"] > 0]
    losses = [t for t in tr if t["pnl_rupees"] <= 0]
    aw = float(np.mean([t["pnl_rupees"] for t in wins])) if wins else 0.0
    al = float(np.mean([t["pnl_rupees"] for t in losses])) if losses else 0.0
    wr = len(wins) / len(tr)
    perf = metrics.from_trades([t["pnl_rupees"] for t in tr], replay_result.get("capital") or 1_000_000)
    return {
        "trades": len(tr),
        "win_rate": round(wr * 100, 1),
        "avg_win": round(aw, 0),
        "avg_loss": round(al, 0),
        "realised_payoff": round(abs(aw / al), 2) if al else None,
        "expectancy_per_trade": round(wr * aw - (1 - wr) * abs(al), 0),
        "exit_reasons": replay_result.get("exit_reasons"),
        "gross_pnl": round(sum(t["pnl_rupees"] for t in tr)
                           + sum(t["entry_price"] * t["qty"] for t in tr) * 0.0025, 0),
        "net_pnl": replay_result.get("net_pnl"),
        "sharpe": perf["sharpe"],
        "sortino": perf["sortino"],
        "max_drawdown": perf["max_drawdown"],
    }


def entry_geometry(df: pd.DataFrame, limits: RiskLimits, step: int = 5) -> dict:
    stops, targets = [], []
    for i in range(200, len(df), step):
        th = build_thesis("X", df.iloc[:i + 1], limits)
        if th.entry and th.stop:
            stops.append(abs(th.entry - th.stop) / th.entry * 100)
        if th.entry and th.target:
            targets.append(abs(th.target - th.entry) / th.entry * 100)
    if not stops:
        return {}
    return {
        "stop_distance_pct": round(float(np.mean(stops)), 2),
        "target_distance_pct": round(float(np.mean(targets)), 2),
        "nominal_reward_risk": round(float(np.mean(targets)) / max(float(np.mean(stops)), 1e-9), 2),
    }


def report(symbols, fetch, limits: RiskLimits, config) -> dict:
    """``fetch(symbol) -> DataFrame`` keeps this module transport-agnostic."""
    rows = []
    for sym in symbols:
        df = fetch(sym)
        rep = paper.replay(sym, df, limits, config)
        rows.append({
            "symbol": sym,
            "ic": information_coefficient(df, limits),
            "score_vs_trailing": score_vs_trailing(df, limits),
            "geometry": entry_geometry(df, limits),
            "trades": trade_shape(rep),
            "net_pnl": rep.get("net_pnl"),
            "return_pct": rep.get("return_pct"),
        })
    net = sum(r["net_pnl"] or 0 for r in rows)
    tr = sum((r["trades"] or {}).get("trades", 0) for r in rows)
    ics = [r["ic"]["spearman"] for r in rows if r["ic"].get("spearman") is not None]
    return {
        "symbols": rows,
        "total_trades": tr,
        "total_net_pnl": round(net, 2),
        "mean_ic": round(float(np.mean(ics)), 3) if ics else None,
        "conclusion": None,
    }
