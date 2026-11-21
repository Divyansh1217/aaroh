"""Entry and exit timing: sweep the parameters we have evidence are wrong.

We know two things from measurement:

* the stop is 3.31% away and the target 6.63%, but only 26% of trades reach the
  target while 57% stop out — the *exit*, not the entry, is where the money
  goes;
* the flow refusal turns a −14.46% result into +9.00%, which is a statement
  about *when not to act*, not about predicting direction.

So "buy and sell at the good time" splits into two questions. Predicting
direction is closed — four methods say no. Choosing the level and the moment
inside a setup is still open, and that is what this module sweeps:

* stop distance (ATR multiple),
* reward:risk,
* time exit (bars),
* and whether to wait for a pullback before entering.

Every variant is charged the real 0.4612% round trip and reported with its
profit factor and hit rate. The winner still has to pass the embargoed gate
(``run.py walkforward``) before anyone acts on it.

Run it: ``python run.py timing``.
"""
from __future__ import annotations

from dataclasses import replace

from ..core import paper
from ..core.paper import PaperConfig

STOP_MULTS = (1.0, 1.5, 2.0, 2.5, 3.0)
REWARD_RISK = (1.5, 2.0, 3.0)
HORIZONS = (10, 20, 40, 60)


def _summarise(r: dict) -> dict:
    tr = r.get("trade_list") or []
    wins = [t for t in tr if t["pnl_rupees"] > 0]
    losses = [t for t in tr if t["pnl_rupees"] <= 0]
    gw = sum(t["pnl_rupees"] for t in wins)
    gl = abs(sum(t["pnl_rupees"] for t in losses))
    return {
        "trades": len(tr),
        "net": r.get("net_pnl"),
        "return_pct": r.get("return_pct"),
        "win_rate": round(len(wins) / len(tr) * 100, 1) if tr else None,
        "profit_factor": round(gw / gl, 2) if gl else None,
        "avg_win": round(sum(t["pnl_rupees"] for t in wins) / len(wins), 0) if wins else 0,
        "avg_loss": round(sum(t["pnl_rupees"] for t in losses) / len(losses), 0) if losses else 0,
    }


def sweep(df, symbol, limits, config, stop_mults=STOP_MULTS,
          reward_risk=REWARD_RISK, horizons=HORIZONS,
          pullback_bars: int | None = None) -> list[dict]:
    """``pullback_bars``: only enter if the close is below the N-bar low."""
    out = []
    for sm in stop_mults:
        for rr in reward_risk:
            for h in horizons:
                lim = replace(limits, atr_stop_mult=sm, reward_risk=rr)
                cfg = PaperConfig(
                    capital=config.capital, cost_buy_pct=config.cost_buy_pct,
                    cost_sell_pct=config.cost_sell_pct,
                    slippage_pct=config.slippage_pct,
                    slippage_exit_pct=config.slippage_exit_pct,
                    horizon=h)

                def entry_ok(window, thesis, _pb=pullback_bars):
                    if _pb is None or not (thesis.qty or 0):
                        return True
                    lows = window["low"].tail(_pb)
                    return float(window["close"].iloc[-1]) <= float(lows.min()) * 1.02

                r = paper.replay(symbol, df, lim, cfg, entry_ok=entry_ok)
                row = {"stop_mult": sm, "reward_risk": rr, "horizon": h,
                       "pullback": pullback_bars}
                row.update(_summarise(r))
                out.append(row)
    return out


def best(rows: list[dict], min_trades: int = 8) -> list[dict]:
    """Rank by profit factor with a trade-count floor, then by return."""
    ok = [r for r in rows if r["trades"] >= min_trades]
    return sorted(ok or rows,
                  key=lambda r: (-(r["profit_factor"] or 0), -(r["return_pct"] or -99)))
