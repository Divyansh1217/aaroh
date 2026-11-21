"""Scenario runner — a point-in-time simulation over a historical window.

Where ``paper.replay`` replays one symbol, this runs a *portfolio* through real
calendar time: on each trading day it marks the book, applies the exit policy,
and decides new entries using only data available up to that day. Decisions are
taken at the close and executed at the **next** open, so the close that triggered
the decision is never the price it gets.

Nothing here sees the future. ``data_fn`` returns full history, but the engine
only ever hands the thesis a frame truncated at the decision day.

    from sentinel.core import scenario
    r = scenario.run(["RELIANCE.NS"], cfg, limits, entry_ok, data_fn)
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from . import execution
from .signal import RiskLimits, build_thesis


@dataclass
class ScenarioConfig:
    start: str = "2024-01-01"
    end: str = "2024-12-31"
    capital: float = 1_000_000.0
    symbols: list[str] | None = None
    max_positions: int = 5
    risk_pct: float = 1.0            # of capital, per trade
    max_position_pct: float = 25.0   # of capital, per position
    exit_policy: str = "time_profit"
    time_profit_wait: int = 10
    time_profit_gain: float = 0.5
    cost_buy_pct: float = 0.131
    cost_sell_pct: float = 0.125
    slippage_pct: float = 0.10
    slippage_exit_pct: float = 0.10

    @classmethod
    def from_settings(cls, s) -> "ScenarioConfig":
        r, bt = s.risk or {}, s.backtest or {}
        c = execution.DEFAULT
        return cls(
            start=str(bt.get("scenario_start", "2024-01-01")),
            end=str(bt.get("scenario_end", "2024-12-31")),
            capital=float(r.get("capital", 1_000_000)),
            max_positions=int(bt.get("max_positions", 5)),
            risk_pct=float(r.get("risk_per_trade_pct", 1.0)),
            max_position_pct=float(r.get("max_position_pct", 25.0)),
            exit_policy=str(bt.get("exit_policy", "time_profit")),
            time_profit_wait=int(bt.get("time_profit_wait", 10)),
            time_profit_gain=float(bt.get("time_profit_gain", 0.5)),
            cost_buy_pct=float(bt.get("cost_buy_pct", c.buy(1.0)["pct"])),
            cost_sell_pct=float(bt.get("cost_sell_pct", c.sell(1.0)["pct"])),
            slippage_pct=float(bt.get("slippage_pct", c.slippage_entry * 100)),
            slippage_exit_pct=float(bt.get("slippage_exit_pct", c.slippage_exit * 100)),
        )


@dataclass
class Position:
    symbol: str
    qty: float
    entry: float
    stop: float
    target: float
    day: object
    bars: int = 0
    peak: float = 0.0
    partial: int = 0


def _round_trip(cfg: ScenarioConfig) -> float:
    return cfg.cost_buy_pct + cfg.cost_sell_pct + cfg.slippage_pct + cfg.slippage_exit_pct


def _qty_for(risk_pct: float, capital: float, entry: float, stop: float,
             max_position_pct: float) -> float:
    risk = capital * risk_pct / 100.0
    per_share = abs(entry - stop)
    if per_share <= 0:
        return 0.0
    q = risk / per_share
    cap = capital * max_position_pct / 100.0 / entry
    return float(max(0.0, min(q, cap)))


def _exit_price(pos: Position, bar: pd.Series, cfg: ScenarioConfig) -> tuple[float, str] | None:
    """Intraday exit check, stop first — the conservative order."""
    high, low, close = float(bar["high"]), float(bar["low"]), float(bar["close"])

    if low <= pos.stop:
        return pos.stop, "stop"
    if high >= pos.target:
        return pos.target, "target"

    risk = (pos.entry - pos.stop) or 1.0
    if cfg.exit_policy == "time_profit" and pos.bars >= cfg.time_profit_wait:
        if close < pos.entry + cfg.time_profit_gain * risk:
            return close, "no_progress"
    if pos.bars >= 20:
        return close, "horizon"
    return None


def run(symbols, cfg: ScenarioConfig, limits: RiskLimits, entry_ok,
        data_fn, index_df: pd.DataFrame | None = None) -> dict:
    """Run the scenario. ``data_fn(symbol)`` returns full OHLCV history."""
    hist = {}
    for s in symbols:
        df = data_fn(s)
        if df is None or not len(df):
            continue
        hist[s.upper()] = df.sort_index()
    if not hist:
        return {"error": "no data", "equity": [], "trades": []}

    days = sorted({d for df in hist.values() for d in df.index})
    lo = pd.Timestamp(cfg.start)
    hi = pd.Timestamp(cfg.end)
    days = [d for d in days if lo <= d <= hi]
    if len(days) < 5:
        return {"error": f"only {len(days)} trading days in window",
                "equity": [], "trades": []}

    cash = float(cfg.capital)
    book: list[Position] = []
    equity, trades = [], []
    pending: list[tuple[str, float, float, float, float, object]] = []

    def mark(day):
        total = cash
        for p in book:
            bar = hist[p.symbol].loc[day]
            px = float(bar["close"])
            total += p.qty * px - p.qty * px * cfg.cost_sell_pct / 100.0
        return total

    for i, day in enumerate(days):
        # 1. exits on today's bar
        for pos in book[:]:
            bar = hist[pos.symbol].loc[day]
            pos.bars += 1
            pos.peak = max(pos.peak, float(bar["high"]))
            hit = _exit_price(pos, bar, cfg)
            if hit is None:
                continue
            px, reason = hit
            gross = (px - pos.entry) * pos.qty
            cost = px * pos.qty * (cfg.cost_sell_pct + cfg.slippage_exit_pct) / 100.0
            pnl = gross - cost
            cash += pos.qty * pos.entry + pnl
            book.remove(pos)
            trades.append({
                "symbol": pos.symbol, "entry": round(pos.entry, 2),
                "exit": round(px, 2), "qty": round(pos.qty, 2),
                "pnl": round(pnl, 2), "reason": reason,
                "opened": str(pos.day.date()), "closed": str(day.date()),
                "bars": pos.bars,
            })

        # 2. fill orders placed on the previous day at today's open
        for sym, stop, target, entry_px, qty, on_day in pending:
            if sym not in hist:
                continue
            try:
                bar = hist[sym].loc[day]
            except KeyError:
                continue
            fill = float(bar["open"])
            cost = fill * qty * (cfg.cost_buy_pct + cfg.slippage_pct) / 100.0
            cash -= fill * qty + cost
            book.append(Position(sym, qty, fill, stop, target, day))
        pending = []

        # 3. equity mark
        equity.append({"t": day.strftime("%Y-%m-%d"), "v": round(mark(day), 2)})

        # 4. decisions at today's close, executed tomorrow
        if i + 1 >= len(days) or len(book) >= cfg.max_positions:
            continue
        for sym, df in hist.items():
            if any(p.symbol == sym for p in book) or any(p[0] == sym for p in pending):
                continue
            frame = df.loc[:day]
            if len(frame) < 30:
                continue
            thesis = build_thesis(sym, frame, limits)
            if thesis.direction != "BUY" or not thesis.qty:
                continue
            if entry_ok is not None and not entry_ok(frame, thesis):
                continue
            qty = _qty_for(cfg.risk_pct, cfg.capital, float(frame["close"].iloc[-1]),
                           thesis.stop, cfg.max_position_pct)
            if qty <= 0:
                continue
            pending.append((sym, thesis.stop, thesis.target,
                            float(frame["close"].iloc[-1]), qty, day))
            break        # one new position per day, in watchlist order

    # close everything at the last mark
    last = days[-1]
    for pos in book[:]:
        bar = hist[pos.symbol].loc[last]
        px = float(bar["close"])
        pnl = (px - pos.entry) * pos.qty - px * pos.qty * (
            cfg.cost_sell_pct + cfg.slippage_exit_pct) / 100.0
        cash += pos.qty * pos.entry + pnl
        trades.append({"symbol": pos.symbol, "entry": round(pos.entry, 2),
                       "exit": round(px, 2), "qty": round(pos.qty, 2),
                       "pnl": round(pnl, 2), "reason": "open_at_end",
                       "opened": str(pos.day.date()), "closed": str(last.date()),
                       "bars": pos.bars})
    final = cash

    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] <= 0]
    gw = sum(t["pnl"] for t in wins)
    gl = abs(sum(t["pnl"] for t in losses))
    curve = [e["v"] for e in equity]
    peak, mdd = curve[0], 0.0
    for v in curve:
        peak = max(peak, v)
        mdd = min(mdd, v - peak)

    # index over the same window
    idx = None
    if index_df is not None and len(index_df):
        w = index_df.loc[(index_df.index >= lo) & (index_df.index <= hi)]
        if len(w) > 1:
            base = float(w["close"].iloc[0])
            idx = {
                "symbol": "Nifty 50",
                "start": float(base),
                "end": float(w["close"].iloc[-1]),
                "return_pct": round((float(w["close"].iloc[-1]) / base - 1) * 100, 2),
                "curve": [round(float(c) / base * cfg.capital, 2) for c in w["close"]],
                "dates": [d.strftime("%Y-%m-%d") for d in w.index],
            }

    return {
        "start": cfg.start, "end": cfg.end,
        "capital": cfg.capital,
        "final": round(final, 2),
        "return_pct": round((final / cfg.capital - 1) * 100, 2),
        "trades": trades,
        "n_trades": len(trades),
        "wins": len(wins), "losses": len(losses),
        "win_rate": round(len(wins) / len(trades) * 100, 1) if trades else None,
        "profit_factor": round(gw / gl, 2) if gl else None,
        "max_drawdown": round(mdd, 2),
        "equity": equity,
        "index": idx,
        "round_trip_cost_pct": _round_trip(cfg),
        "engine": "point-in-time · decide at close, fill at next open",
    }
