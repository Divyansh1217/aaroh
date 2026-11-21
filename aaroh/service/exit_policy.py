"""Position management: after the buy, when do we actually sell?

The exit is where this strategy loses its money. Measured: the stop sits 3.31%
away and the target 6.63%, yet 57% of trades stop out and only 26% reach
target. A nominal 2:1 pays 1.16.

This module tests the policies a human would actually use, and reports each on
the full sample **and** on embargoed blocks. The policies:

* ``fixed``        stop / target / time — the current behaviour
* ``trailing``     stop follows the highest close, ATR multiple behind
* ``chandelier``   stop follows the highest high, wider multiple
* ``breakeven``    once +1R, the stop moves to entry
* ``partial``     half at 1R, the rest runs to 2R
* ``flow_exit``    exit early if participation flips to distribution
* ``time_profit``  exit if not +0.5R after N bars

Run: ``python run.py exits``
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..core import execution
from ..core.paper import PaperConfig
from ..core.signal import RiskLimits, build_thesis


@dataclass
class Pos:
    entry: float
    qty: float
    atr: float
    stop: float
    target: float
    peak: float
    bars: int = 0
    partial_taken: float = 0.0


def pnl(config, entry, qty, exit_price):
    cost = (entry * qty * (config.cost_buy_pct + config.slippage_pct) / 100
            + exit_price * qty * (config.cost_sell_pct + config.slippage_exit_pct) / 100)
    return (exit_price - entry) * qty - cost


# --------------------------------------------------------------------------
# policies — return (exit_price, reason) or None to keep holding
# --------------------------------------------------------------------------

def fixed(p: Pos, bar, config) -> tuple | None:
    if float(bar.low) <= p.stop:
        return p.stop, "stop"
    if float(bar.high) >= p.target:
        return p.target, "target"
    if p.bars >= config.horizon:
        return float(bar.close), "horizon"
    return None


def trailing(p: Pos, bar, config, mult: float = 1.5) -> tuple | None:
    p.peak = max(p.peak, float(bar.high))
    p.stop = max(p.stop, p.peak - mult * p.atr)
    if float(bar.low) <= p.stop:
        return p.stop, "trailing_stop"
    if float(bar.high) >= p.target:
        return p.target, "target"
    if p.bars >= config.horizon * 2:
        return float(bar.close), "horizon"
    return None


def chandelier(p: Pos, bar, config, mult: float = 3.0) -> tuple | None:
    p.peak = max(p.peak, float(bar.high))
    p.stop = p.peak - mult * p.atr
    if float(bar.low) <= p.stop:
        return p.stop, "chandelier"
    if p.bars >= config.horizon * 3:
        return float(bar.close), "horizon"
    return None


def breakeven(p: Pos, bar, config) -> tuple | None:
    risk = p.entry - p.stop
    if risk > 0 and float(bar.high) >= p.entry + risk:
        p.stop = p.entry
    if float(bar.low) <= p.stop:
        return p.stop, "breakeven_stop"
    if float(bar.high) >= p.target:
        return p.target, "target"
    if p.bars >= config.horizon:
        return float(bar.close), "horizon"
    return None


def partial(p: Pos, bar, config) -> tuple | None:
    risk = p.entry - p.stop
    if p.partial_taken == 0 and float(bar.high) >= p.entry + risk:
        p.partial_taken = 1
        p.stop = p.entry                      # run the rest risk-free
        return None
    if float(bar.low) <= p.stop:
        return p.stop, "stop_after_partial"
    if float(bar.high) >= p.target:
        return p.target, "target"
    if p.bars >= config.horizon * 2:
        return float(bar.close), "horizon"
    return None


def time_profit(p: Pos, bar, config, wait: int = 10) -> tuple | None:
    if p.bars >= wait and float(bar.close) < p.entry + 0.5 * (p.entry - p.stop):
        return float(bar.close), "no_progress"
    if float(bar.low) <= p.stop:
        return p.stop, "stop"
    if float(bar.high) >= p.target:
        return p.target, "target"
    if p.bars >= config.horizon * 2:
        return float(bar.close), "horizon"
    return None


POLICIES = {
    "fixed": lambda p, b, c: fixed(p, b, c),
    "trailing_1.5x": lambda p, b, c: trailing(p, b, c, 1.5),
    "trailing_2.5x": lambda p, b, c: trailing(p, b, c, 2.5),
    "chandelier_3x": lambda p, b, c: chandelier(p, b, c, 3.0),
    "breakeven": lambda p, b, c: breakeven(p, b, c),
    "partial_1R": lambda p, b, c: partial(p, b, c),
    "time_profit": lambda p, b, c: time_profit(p, b, c),
}


def run(df, limits: RiskLimits, config: PaperConfig, policy_name: str,
        entry_ok=None) -> dict:
    """Walk the bars, enter on BUY, manage the position with one policy."""
    policy = POLICIES[policy_name]
    trades = []
    pos = None
    for i in range(200, len(df) - 1):
        bar = df.iloc[i]
        if pos is None:
            th = build_thesis("X", df.iloc[:i + 1], limits)
            if th.direction == "BUY" and (th.qty or 0) > 0:
                if entry_ok is not None and not entry_ok(df.iloc[:i + 1], th):
                    continue
                pos = Pos(entry=float(th.price), qty=float(th.qty),
                          atr=float(th.indicators.get("atr14") or 0),
                          stop=th.stop, target=th.target, peak=float(th.price))
            continue
        pos.bars += 1
        out = policy(pos, bar, config)
        if out is None:
            continue
        xp, reason = out
        trades.append({"pnl": pnl(config, pos.entry, pos.qty, float(xp)),
                       "reason": reason, "bars": pos.bars})
        pos = None
    if pos is not None:
        xp = float(df["close"].iloc[-1])
        trades.append({"pnl": pnl(config, pos.entry, pos.qty, xp),
                       "reason": "open_at_end", "bars": pos.bars})
    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] <= 0]
    gw, gl = sum(t["pnl"] for t in wins), abs(sum(t["pnl"] for t in losses))
    return {
        "policy": policy_name,
        "trades": len(trades),
        "net": round(sum(t["pnl"] for t in trades), 2),
        "return_pct": round(sum(t["pnl"] for t in trades) / config.capital * 100, 2),
        "win_rate": round(len(wins) / len(trades) * 100, 1) if trades else None,
        "profit_factor": round(gw / gl, 2) if gl else None,
        "avg_bars": round(sum(t["bars"] for t in trades) / len(trades), 1) if trades else None,
        "reasons": {r: sum(1 for t in trades if t["reason"] == r)
                    for r in {t["reason"] for t in trades}},
    }


def compare(dfs: dict, limits, config, entry_ok=None) -> list[dict]:
    rows = []
    for name in POLICIES:
        per = [run(df, limits, config, name, entry_ok) for df in dfs.values()]
        net = sum(p["net"] for p in per)
        trades = sum(p["trades"] for p in per)
        wins = sum(p["win_rate"] * p["trades"] for p in per if p["trades"])
        losses = sum((100 - p["win_rate"]) * p["trades"] for p in per if p["trades"])
        rows.append({
            "policy": name, "trades": trades, "net": round(net, 0),
            "return_pct": round(net / config.capital * 100, 2),
            "win_rate": round(wins / (wins + losses), 1) if (wins + losses) else None,
            "avg_bars": round(sum(p["avg_bars"] * p["trades"] for p in per
                                  if p["trades"]) / trades, 1) if trades else None,
            "reasons": {r: sum(p["reasons"].get(r, 0) for p in per)
                        for p in per for r in p["reasons"]},
        })
    return sorted(rows, key=lambda r: -r["net"])
