"""Walk-forward backtest of the deterministic signal.

This is where most ideas die, and that is its job. It trades the signal on
historical data with real costs and slippage, and reports in-sample and
out-of-sample results separately. The LLM reasoning layer is deliberately
NOT backtested here: only the deterministic signal is testable.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import signal
from ..endpoints import market_data
from ..models import RiskLimits


@dataclass
class Trade:
    entry_date: str
    exit_date: str
    direction: str
    entry: float
    exit: float
    pnl_pct: float
    result: str
    reason: str


@dataclass
class BacktestResult:
    symbol: str
    trades: list[Trade] = field(default_factory=list)
    cost_pct: float = 0.15
    slippage_pct: float = 0.10
    horizon: int = 20

    def _metrics(self, trades: list[Trade]) -> dict:
        if not trades:
            return {"trades": 0}
        pnls = [t.pnl_pct for t in trades]
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p <= 0]
        equity = 1.0
        peak = 1.0
        mdd = 0.0
        for p in pnls:
            equity *= 1 + p / 100
            peak = max(peak, equity)
            mdd = min(mdd, (equity - peak) / peak)
        gross_win = sum(wins) if wins else 0.0
        gross_loss = abs(sum(losses)) if losses else 0.0
        return {
            "trades": len(trades),
            "win_rate": round(len(wins) / len(trades) * 100, 1),
            "avg_pnl_pct": round(sum(pnls) / len(pnls), 2),
            "total_return_pct": round((equity - 1) * 100, 2),
            "max_drawdown_pct": round(mdd * 100, 2),
            "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else None,
        }

    def summary(self) -> dict:
        n = len(self.trades)
        cut = int(n * 2 / 3) if n >= 3 else n
        return {
            "symbol": self.symbol,
            "cost_pct": self.cost_pct,
            "slippage_pct": self.slippage_pct,
            "horizon_days": self.horizon,
            "all": self._metrics(self.trades),
            "in_sample": self._metrics(self.trades[:cut]),
            "out_of_sample": self._metrics(self.trades[cut:]),
        }


def forward_return(df, thesis, *, horizon: int = 20, cost_buy_pct: float = 0.1366,
                   cost_sell_pct: float = 0.1246,
                   slippage_pct: float = 0.10) -> float | None:
    """Net return (%) if ``thesis`` were traded over ``df``.

    ``df`` starts on the entry day. Entry is taken at the open with slippage;
    the exit is the first touch of the stop or target, else the close of the
    last bar in the horizon. Costs are charged both ways.
    """
    if df.empty or thesis.direction == "NEUTRAL" or not thesis.stop or not thesis.target:
        return None
    entry = float(df["open"].iloc[0]) * (1 + slippage_pct / 100)
    last = min(horizon, len(df) - 1)
    exit_price = None
    for j in range(last + 1):
        high = float(df["high"].iloc[j])
        low = float(df["low"].iloc[j])
        if thesis.direction == "BUY":
            if low <= thesis.stop:
                exit_price = thesis.stop
                break
            if high >= thesis.target:
                exit_price = thesis.target
                break
        else:
            if high >= thesis.stop:
                exit_price = thesis.stop
                break
            if low <= thesis.target:
                exit_price = thesis.target
                break
    if exit_price is None:
        exit_price = float(df["close"].iloc[last])
    if thesis.direction == "BUY":
        ce = entry * (1 + cost_buy_pct / 100)
        cx = exit_price * (1 - cost_sell_pct / 100)
        return round((cx - ce) / ce * 100, 2)
    ce = entry * (1 - cost_buy_pct / 100)
    cx = exit_price * (1 + cost_sell_pct / 100)
    return round((ce - cx) / ce * 100, 2)


def backtest(
    symbol: str,
    limits: RiskLimits | None = None,
    *,
    period: str = "3y",
    cost_buy_pct: float = 0.1366,
    cost_sell_pct: float = 0.1246,
    slippage_pct: float = 0.10,
    horizon: int = 20,
    min_history: int = 200,
) -> BacktestResult:
    limits = limits or RiskLimits()
    rows = market_data.history(symbol, period=period, interval="1d")
    df = market_data.to_frame(rows)
    res = BacktestResult(symbol=symbol, cost_pct=round(cost_buy_pct + cost_sell_pct, 4),
                         slippage_pct=slippage_pct, horizon=horizon)

    for t in range(min_history, len(df) - 1):
        window = df.iloc[: t + 1]
        th = signal.build_thesis(symbol, window, limits)
        if th.direction == "NEUTRAL" or not th.stop or not th.target:
            continue

        entry_day = t + 1
        raw_entry = float(df["open"].iloc[entry_day])
        entry = raw_entry * (1 + slippage_pct / 100)

        exit_price = None
        reason = "horizon"
        last = min(entry_day + horizon, len(df) - 1)
        for j in range(entry_day, last + 1):
            high = float(df["high"].iloc[j])
            low = float(df["low"].iloc[j])
            if th.direction == "BUY":
                if low <= th.stop:
                    exit_price, reason = th.stop, "stop"
                    break
                if high >= th.target:
                    exit_price, reason = th.target, "target"
                    break
            else:
                if high >= th.stop:
                    exit_price, reason = th.stop, "stop"
                    break
                if low <= th.target:
                    exit_price, reason = th.target, "target"
                    break
        if exit_price is None:
            exit_price = float(df["close"].iloc[last])

        if th.direction == "BUY":
            cost_entry = entry * (1 + cost_buy_pct / 100)
            cost_exit = exit_price * (1 - cost_sell_pct / 100)
            pnl = (cost_exit - cost_entry) / cost_entry * 100
        else:
            cost_entry = entry * (1 - cost_sell_pct / 100)
            cost_exit = exit_price * (1 + cost_buy_pct / 100)
            pnl = (cost_entry - cost_exit) / cost_entry * 100

        res.trades.append(
            Trade(
                entry_date=str(df.index[entry_day].date()),
                exit_date=str(df.index[last].date()),
                direction=th.direction,
                entry=round(entry, 2),
                exit=round(exit_price, 2),
                pnl_pct=round(pnl, 2),
                result="win" if pnl > 0 else "loss",
                reason=reason,
            )
        )

    return res
