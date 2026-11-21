"""The real test: does the fundamental score predict, over time, without look-ahead?

The one-date cross-section in ``run.py fundamentals`` has n=8 and proves
nothing. This module rebuilds the fundamental score **point in time** — each
figure stamped with the date it became public — then measures the
cross-sectional rank correlation between the score and the forward return at
every decision date.

That is the number that decides whether fundamentals belong in the strategy.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..core import fundamental


def _norm(v, lo, hi):
    if v is None:
        return 0.0
    return max(-1.0, min(1.0, (v - lo) / (hi - lo) * 2 - 1))


def historical_score(rec: dict, prev: dict | None,
                     price: float, price_3y: float | None) -> dict:
    """Score one annual record using only what was public on ``usable_from``."""
    sg = rec.get("sales_growth")
    profit = rec.get("net_profit")
    prev_profit = (prev or {}).get("net_profit")
    pg = None
    if profit is not None and prev_profit:
        pg = (profit - prev_profit) / abs(prev_profit) * 100

    margin = (profit / rec["sales"] * 100) if (profit is not None and rec.get("sales")) else None
    reserves = rec.get("reserves")
    borrowings = rec.get("borrowings")
    de = (borrowings / reserves) if (borrowings is not None and reserves) else None

    price_3y_ret = None
    if price and price_3y:
        price_3y_ret = (price / price_3y - 1) * 100

    comp = {
        "growth": round(0.6 * _norm(sg, -20, 30) + 0.4 * _norm(pg, -20, 40), 3),
        "profitability": round(_norm(margin, 0, 25), 3),
        "leverage": round(-_norm(de, 0.0, 2.0), 3),
        "valuation": round(-_norm((price_3y_ret or 0) - (pg or 0), -30, 60), 3),
    }
    weights = {"growth": 0.40, "profitability": 0.25, "leverage": 0.15, "valuation": 0.20}
    total = round(sum(comp[k] * weights[k] for k in weights) * 5.0, 3)
    return {"composite": total, "components": comp,
            "price_3y_ret": price_3y_ret, "profit_growth": pg}


def _price_at(df: pd.DataFrame, date: pd.Timestamp):
    """Last close on or before ``date``."""
    sub = df[df.index <= date]
    if sub.empty:
        return None
    return float(sub["close"].iloc[-1])


def run(symbols, fetch_history, fetch_prices, horizon: int = 60) -> dict:
    """Cross-sectional rank IC of the point-in-time score vs forward return."""
    per_date: dict[str, list[tuple[str, float, float]]] = {}

    for sym in symbols:
        hist = fetch_history(sym)
        if not hist.get("available") or not hist.get("annual"):
            continue
        df = fetch_prices(sym)
        if df is None or len(df) < horizon + 10:
            continue
        recs = hist["annual"]
        for i, rec in enumerate(recs):
            date = pd.Timestamp(rec["usable_from"])
            price = _price_at(df, date)
            if price is None:
                continue
            past = df[df.index <= date]
            if len(past) < 30:
                continue
            price_3y = float(past["close"].iloc[-min(756, len(past) - 1)])
            sc = historical_score(rec, recs[i - 1] if i else None, price, price_3y)
            fwd = df[df.index > date]
            if len(fwd) <= horizon:
                continue
            fwd_ret = float(fwd["close"].iloc[horizon - 1] / price - 1) * 100
            per_date.setdefault(date.strftime("%Y-%m-%d"), []).append(
                (sym, sc["composite"], fwd_ret))

    ics = []
    detail = []
    for date, rows in sorted(per_date.items()):
        if len(rows) < 4:
            continue
        score = pd.Series([r[1] for r in rows])
        fwd = pd.Series([r[2] for r in rows])
        if score.std() == 0 or fwd.std() == 0:
            continue
        sp = float(score.corr(fwd, method="spearman"))
        ics.append(sp)
        detail.append({"date": date, "n": len(rows), "spearman": round(sp, 4),
                       "best": max(rows, key=lambda r: r[1])[0],
                       "worst": min(rows, key=lambda r: r[1])[0]})

    if not ics:
        return {"available": False, "reason": "not enough overlapping dates",
                "dates": len(per_date)}

    mean = float(np.mean(ics))
    return {
        "available": True,
        "horizon_days": horizon,
        "dates": len(ics),
        "mean_spearman": round(mean, 4),
        "median_spearman": round(float(np.median(ics)), 4),
        "hit_rate": round(sum(1 for x in ics if x > 0) / len(ics) * 100, 1),
        "verdict": ("positive" if mean > 0.1 else
                    "negative" if mean < -0.1 else "no signal"),
        "per_date": detail,
    }
