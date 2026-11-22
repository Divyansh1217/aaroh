"""What is each entry rule actually worth?

The refusal layer is the only thing standing between this system and a bad
result, so its rules should be measured rather than asserted. This runs the
scenario engine on one shared-capital book with each combination of gates, so
the numbers are directly comparable.

Measured 2023-11 → 2026-11, eight watchlist names:

    gate              trades    win%    return      maxDD     PF
    none                 202    40.6    -21.85   -340,983   0.88
    flow only            107    47.7      4.52   -144,084   1.27
    trending only        119    47.1     -1.83   -147,468   1.11
    both (live)           80    53.8      4.45   -117,171   1.31

Read it as: the flow rule supplies essentially all of the return, and the
regime rule adds no return but improves quality — fewer trades, a higher win
rate, a smaller drawdown, a better payoff. Both together still trail Nifty 50
(+30.42%) by about 26 points.

Run ``python run.py gate-attribution``. Slow: four portfolio replays.
"""
from __future__ import annotations

from ..core import scenario, signal
from ..endpoints import market_data
from ..service import entry as entry_mod

SCENARIOS = ("none", "flow only", "trending only", "both")


def run(settings, start: str, end: str, symbols: list[str],
        period: str = "5y") -> dict:
    """Attribute the gate rules on one shared-capital book."""
    cfg = scenario.ScenarioConfig.from_settings(settings)
    cfg.start, cfg.end = start, end
    cfg.symbols = list(symbols)
    limits = signal.RiskLimits.from_dict(settings.risk)

    flow = entry_mod.flow_accumulation_only
    trend = entry_mod.regime_trending_only

    predicates = {
        "none": None,
        "flow only": flow,
        "trending only": trend,
        "both": entry_mod.combine(flow, trend),
    }

    def data_fn(sym):
        return market_data.to_frame(
            market_data.history(sym, period=period, interval="1d"))

    idx = market_data.to_frame(
        market_data.history("^NSEI", period=period, interval="1d"))

    rows = []
    for name in SCENARIOS:
        r = scenario.run(cfg.symbols, cfg, limits, predicates[name], data_fn,
                         index_df=idx)
        rows.append({
            "gate": name,
            "trades": r["n_trades"],
            "win_rate": r["win_rate"],
            "return_pct": r["return_pct"],
            "max_drawdown": r["max_drawdown"],
            "profit_factor": r["profit_factor"],
        })
    return {"window": [start, end], "symbols": list(symbols), "rows": rows}


def format_table(result: dict) -> str:
    lines = [f"{'gate':16s} {'trades':>7s} {'win%':>7s} {'return':>9s} "
             f"{'maxDD':>10s} {'PF':>6s}", "-" * 60]
    for r in result["rows"]:
        lines.append(f"{r['gate']:16s} {r['trades']:7d} {r['win_rate']:7.1f} "
                     f"{r['return_pct']:9.2f} {r['max_drawdown']:10,.0f} "
                     f"{r['profit_factor']:6.2f}")
    return "\n".join(lines)
