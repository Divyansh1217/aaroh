"""Live forward paper trading.

The point of this module: run the strategy against data as it arrives, never
place an order, and be able to answer "are we profitable?" honestly.

Two modes:

* ``PaperTracker.sync(symbol, df)`` — the live mode. Call it after the market
  prints a bar. It marks open positions to market, takes stops/targets/time
  exits, and opens new ones when the signal says BUY. Every row lives in
  ``data/paper.db``, so the answer survives a restart.
* ``replay(symbol, df, ...)`` — the same rules walked over history, with no
  database, so you can see the equity curve before risking a rupee.

Conservative exit order: stop is checked before target on the same bar. A bar
that both stops and targets is a stop. That is the honest reading of daily
data, and it is the reason the numbers here are lower than a naive backtest.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .config import DATA_DIR
from . import db as _db
from . import regime
from .signal import RiskLimits, build_thesis, decision_score

PAPER_DB = DATA_DIR / "paper.db"

# "buy" = buy strength (default); "sell" = contrarian, buy weakness.
_ENTRY_DIRECTION = {"buy": "BUY", "sell": "SELL"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS paper_positions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol        TEXT NOT NULL,
    direction     TEXT NOT NULL,
    qty           REAL NOT NULL,
    entry_price   REAL NOT NULL,
    entry_ts      TEXT NOT NULL,
    stop          REAL,
    target        REAL,
    horizon       INTEGER,
    bars_held     INTEGER DEFAULT 0,
    last_price    REAL,
    decision_score REAL,
    regime        TEXT,
    rationale     TEXT,
    status        TEXT DEFAULT 'OPEN',
    exit_price    REAL,
    exit_ts       TEXT,
    exit_reason   TEXT,
    pnl_rupees    REAL,
    pnl_pct       REAL
);
CREATE INDEX IF NOT EXISTS idx_paper_symbol ON paper_positions(symbol);
CREATE INDEX IF NOT EXISTS idx_paper_status ON paper_positions(status);
"""


@dataclass
class PaperConfig:
    capital: float = 1_000_000.0
    cost_buy_pct: float = 0.131      # all buy-side charges as one number
    cost_sell_pct: float = 0.125     # all sell-side charges as one number
    slippage_pct: float = 0.10       # entry slippage
    slippage_exit_pct: float = 0.10  # exit slippage
    horizon: int = 20               # bars before a time exit
    exit_policy: str = "time_profit"  # fixed | time_profit
    time_profit_wait: int = 10        # bars to prove itself
    time_profit_gain: float = 0.5     # needs this many R, else exit
    max_positions: int = 5
    require_trending: bool = False  # only enter when regime.kind == "trending"

    @classmethod
    def from_settings(cls, s) -> "PaperConfig":
        bt = s.backtest or {}
        from . import execution
        c = execution.DEFAULT
        return cls(
            capital=float((s.risk or {}).get("capital", 1_000_000)),
            cost_buy_pct=float(bt.get("cost_buy_pct", c.buy(1.0)["pct"])),
            cost_sell_pct=float(bt.get("cost_sell_pct", c.sell(1.0)["pct"])),
            slippage_pct=float(bt.get("slippage_pct", c.slippage_entry * 100)),
            slippage_exit_pct=float(bt.get("slippage_exit_pct", c.slippage_exit * 100)),
            horizon=int(bt.get("horizon", 20)),
            exit_policy=str(bt.get("exit_policy", "time_profit")),
            time_profit_wait=int(bt.get("time_profit_wait", 10)),
            time_profit_gain=float(bt.get("time_profit_gain", 0.5)),
            require_trending=bool(bt.get("require_trending", False)),
        )

    @property
    def round_trip_pct(self) -> float:
        """What one round trip really costs, slippage on both sides."""
        return round(self.cost_buy_pct + self.cost_sell_pct
                     + self.slippage_pct + self.slippage_exit_pct, 4)


# --------------------------------------------------------------------------
# storage
# --------------------------------------------------------------------------

def _connect():
    """SQLite locally, Postgres when DATABASE_URL is set."""
    c = _db.connect(PAPER_DB)
    c.executescript(SCHEMA)
    return c


def _open_rows(symbol: str | None = None, status: str = "OPEN") -> list[dict]:
    with _connect() as db:
        if symbol:
            rows = db.execute(
                "SELECT * FROM paper_positions WHERE symbol=? AND status=? ORDER BY id",
                (symbol.upper(), status)).fetchall()
        else:
            rows = db.execute(
                "SELECT * FROM paper_positions WHERE status=? ORDER BY id",
                (status,)).fetchall()
        return [dict(r) for r in rows]


def positions(symbol: str | None = None, status: str = "OPEN") -> list[dict]:
    return _open_rows(symbol, status)


# --------------------------------------------------------------------------
# live tracker
# --------------------------------------------------------------------------

class PaperTracker:
    def __init__(self, limits: RiskLimits, config: PaperConfig | None = None):
        self.limits = limits
        self.config = config or PaperConfig(capital=limits.capital)

    # -- internals ---------------------------------------------------------

    def _entry_cost(self, price: float, qty: float) -> float:
        return price * qty * (self.config.cost_buy_pct + self.config.slippage_pct) / 100.0

    def _exit_cost(self, price: float, qty: float) -> float:
        return price * qty * (self.config.cost_sell_pct + self.config.slippage_exit_pct) / 100.0

    def _open(self, symbol: str, thesis) -> dict:
        price = float(thesis.price)
        qty = int(thesis.qty or 0)
        entry_ts = dt.datetime.now().isoformat(timespec="seconds")
        with _connect() as db:
            cur = db.execute(
                """INSERT INTO paper_positions
                   (symbol, direction, qty, entry_price, entry_ts, stop, target,
                    horizon, last_price, decision_score, regime, rationale)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (symbol.upper(), thesis.direction, qty, price, entry_ts,
                 thesis.stop, thesis.target, self.config.horizon, price,
                 decision_score(thesis), thesis.indicators.get("regime", ""),
                 thesis.rationale))
            pid = cur.lastrowid
        return {"id": pid, "symbol": symbol.upper(), "qty": qty,
                "entry_price": price, "entry_ts": entry_ts,
                "stop": thesis.stop, "target": thesis.target,
                "decision_score": decision_score(thesis)}

    def _settle(self, row: dict, exit_price: float, reason: str,
                exit_ts: str) -> dict:
        qty = float(row["qty"])
        entry = float(row["entry_price"])
        cost = self._entry_cost(entry, qty) + self._exit_cost(exit_price, qty)
        pnl = (exit_price - entry) * qty - cost
        pnl_pct = pnl / (entry * qty) * 100.0 if entry * qty else 0.0
        with _connect() as db:
            db.execute(
                """UPDATE paper_positions SET status='CLOSED', exit_price=?, exit_ts=?,
                   exit_reason=?, pnl_rupees=?, pnl_pct=? WHERE id=?""",
                (exit_price, exit_ts, reason, round(pnl, 2), round(pnl_pct, 3), row["id"]))
        return {"id": row["id"], "symbol": row["symbol"], "qty": qty,
                "entry_price": entry, "exit_price": exit_price,
                "exit_ts": exit_ts, "reason": reason,
                "bars_held": row["bars_held"], "pnl_rupees": round(pnl, 2),
                "pnl_pct": round(pnl_pct, 3)}

    def _apply_bars(self, row: dict, df: pd.DataFrame) -> dict | None:
        """Walk the bars this position has not seen yet; return a close or None."""
        after = df[df.index > pd.Timestamp(row["entry_ts"])] if row.get("entry_ts") else df.iloc[0:0]
        new = after.iloc[int(row.get("bars_held") or 0):]
        if new.empty:
            return None

        exit_price = None
        reason = None
        bars = int(row.get("bars_held") or 0)
        for bar in new.itertuples():
            low = float(bar.low)
            high = float(bar.high)
            if row["stop"] is not None and low <= float(row["stop"]):
                exit_price, reason = float(row["stop"]), "stop"
                break
            if row["target"] is not None and high >= float(row["target"]):
                exit_price, reason = float(row["target"]), "target"
                break
            bars += 1
            last_close = float(bar.close)

        if exit_price is None and self.config.exit_policy == "time_profit" \
                and bars >= self.config.time_profit_wait:
            risk = (float(row["entry_price"]) - float(row["stop"])) if row.get("stop") else 0.0
            need = float(row["entry_price"]) + self.config.time_profit_gain * risk
            if risk > 0 and float(new.iloc[-1]["close"]) < need:
                exit_price, reason = float(new.iloc[-1]["close"]), "no_progress"
        if exit_price is None and bars >= int(row.get("horizon") or 0):
            exit_price, reason = float(new.iloc[-1]["close"]), "horizon"
            bars = int(row.get("horizon") or 0)

        with _connect() as db:
            db.execute("UPDATE paper_positions SET bars_held=?, last_price=? WHERE id=?",
                       (bars, float(new.iloc[-1]["close"]), row["id"]))
        row["bars_held"] = bars
        if exit_price is None:
            return None
        return self._settle(row, exit_price, reason,
                            new.index[-1].isoformat(timespec="seconds"))

    # -- public ------------------------------------------------------------

    def sync(self, symbol: str, df: pd.DataFrame, entry_ok=None) -> dict:
        """One live pass for one symbol. Idempotent on the same bar."""
        out = {"symbol": symbol.upper(), "opened": None, "closed": [], "skipped": None}
        for row in _open_rows(symbol):
            closed = self._apply_bars(row, df)
            if closed:
                out["closed"].append(closed)
        if _open_rows(symbol):
            return out
        thesis = build_thesis(symbol.upper(), df, self.limits)
        if entry_ok is not None and not entry_ok(df, thesis):
            out["skipped"] = "entry filter declined"
            return out
        if len(_open_rows()) >= self.config.max_positions:
            out["skipped"] = f"max positions ({self.config.max_positions}) reached"
            return out
        if thesis.direction == "BUY" and (thesis.qty or 0) > 0:
            if self.config.require_trending:
                rg = regime.classify(thesis.indicators)
                if rg.kind != "trending":
                    out["skipped"] = f"regime {rg.kind} (require trending)"
                    return out
            out["opened"] = self._open(symbol, thesis)
        else:
            out["skipped"] = f"{thesis.direction} · composite {thesis.composite:+.1f}"
        return out

    def close(self, position_id: int, price: float, reason: str = "manual") -> dict:
        with _connect() as db:
            row = db.execute("SELECT * FROM paper_positions WHERE id=? AND status='OPEN'",
                             (position_id,)).fetchone()
        if not row:
            raise LookupError(f"no open paper position {position_id}")
        row = dict(row)
        return self._settle(row, float(price), reason, dt.datetime.now().isoformat(timespec="seconds"))

    def sync_all(self, frames: dict[str, pd.DataFrame]) -> list[dict]:
        return [self.sync(sym, df) for sym, df in frames.items()]


# --------------------------------------------------------------------------
# reporting
# --------------------------------------------------------------------------

def unrealised(row: dict, cost_pct: float = 0.125) -> float:
    """Mark an open paper position to its last price, net of the exit cost."""
    qty = float(row["qty"])
    entry = float(row["entry_price"])
    last = float(row.get("last_price") or entry)
    return (last - entry) * qty - last * qty * cost_pct / 100.0


def summary(capital: float | None = None, cost_pct: float = 0.125) -> dict:
    capital = capital if capital is not None else PaperConfig().capital
    cfg = PaperConfig(capital=capital, cost_sell_pct=cost_pct)
    open_rows = _open_rows(status="OPEN")
    closed = _open_rows(status="CLOSED")
    realised = sum(float(r["pnl_rupees"] or 0) for r in closed)
    unreal = sum(unrealised(r, cfg.cost_sell_pct) for r in open_rows)
    wins = [r for r in closed if float(r["pnl_rupees"] or 0) > 0]
    losses = [r for r in closed if float(r["pnl_rupees"] or 0) <= 0]
    gross_win = sum(float(r["pnl_rupees"]) for r in wins)
    gross_loss = abs(sum(float(r["pnl_rupees"]) for r in losses))
    eq = _equity(closed)
    peak, mdd = 0.0, 0.0
    for v in eq:
        peak = max(peak, v)
        mdd = min(mdd, v - peak)
    return {
        "capital": capital,
        "open_positions": len(open_rows),
        "closed_trades": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / len(closed) * 100, 1) if closed else None,
        "realised_pnl": round(realised, 2),
        "unrealised_pnl": round(unreal, 2),
        "total_pnl": round(realised + unreal, 2),
        "profit_pct": round((realised + unreal) / capital * 100, 3),
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else None,
        "max_drawdown": round(mdd, 2),
        "avg_pnl_pct": round(sum(float(r["pnl_pct"] or 0) for r in closed) / len(closed), 3) if closed else None,
        "equity": [round(v, 2) for v in eq],
    }


def _equity(closed: list[dict]) -> list[float]:
    eq, cash = [], 0.0
    for r in sorted(closed, key=lambda x: x.get("exit_ts") or ""):
        cash += float(r["pnl_rupees"] or 0)
        eq.append(cash)
    return eq


# --------------------------------------------------------------------------
# historical replay (pure, no database)
# --------------------------------------------------------------------------

def replay(symbol: str, df: pd.DataFrame, limits: RiskLimits,
           config: PaperConfig | None = None, start: int = 200,
           context_fn=None, entry_ok=None, entry_mode: str = "buy") -> dict:
    """Walk the paper rules over history. No orders, no database."""
    config = config or PaperConfig(capital=limits.capital)
    tr = PaperTracker(limits, config)
    trades: list[dict] = []
    pos: dict | None = None
    equity: list[float] = []
    cash = 0.0

    for i in range(start, len(df)):
        window = df.iloc[:i + 1]
        bar = df.iloc[i]
        if pos is None:
            th = build_thesis(symbol.upper(), window, limits)
            if th.direction == _ENTRY_DIRECTION[entry_mode] and (th.qty or 0) > 0:
                if config.require_trending and regime.classify(th.indicators).kind != "trending":
                    equity.append(cash)
                    continue
                if entry_ok is not None and not entry_ok(window, th):
                    equity.append(cash)
                    continue
                ctx = context_fn(window, th) if context_fn else None
                stop, target = th.stop, th.target
                if entry_mode == "sell":
                    # Contrarian long: a SELL thesis says price is stretched
                    # down, so the same risk distance becomes the upside.
                    risk = (th.stop - th.entry) if (th.stop and th.entry) else 0.0
                    stop = (th.entry - risk) if th.entry else None
                    target = (th.entry + limits.reward_risk * risk) if th.entry else None
                pos = {
                    "id": 0, "symbol": symbol.upper(), "qty": float(th.qty),
                    "entry_price": float(th.price),
                    "entry_ts": window.index[-1].isoformat(timespec="seconds"),
                    "stop": stop, "target": target,
                    "horizon": config.horizon, "bars_held": 0,
                    "last_price": float(th.price),
                }
            equity.append(cash)
            continue

        after = window[window.index > pd.Timestamp(pos["entry_ts"])]
        new = after.iloc[pos["bars_held"]:]
        exit_price = reason = None
        bars = pos["bars_held"]
        for b in new.itertuples():
            if pos["stop"] is not None and float(b.low) <= float(pos["stop"]):
                exit_price, reason = float(pos["stop"]), "stop"
                break
            if pos["target"] is not None and float(b.high) >= float(pos["target"]):
                exit_price, reason = float(pos["target"]), "target"
                break
            bars += 1
        if exit_price is None and config.exit_policy == "time_profit" \
                and bars >= config.time_profit_wait:
            risk = (pos["entry_price"] - pos["stop"]) if pos.get("stop") else 0.0
            need = pos["entry_price"] + config.time_profit_gain * risk
            if risk > 0 and float(new.iloc[-1]["close"]) < need:
                exit_price, reason = float(new.iloc[-1]["close"]), "no_progress"
        if exit_price is None and bars >= config.horizon:
            exit_price, reason = float(new.iloc[-1]["close"]), "horizon"
            bars = config.horizon

        pos["bars_held"] = bars
        pos["last_price"] = float(new.iloc[-1]["close"]) if len(new) else pos["last_price"]
        equity.append(cash)
        if exit_price is None:
            continue

        qty = pos["qty"]
        entry = pos["entry_price"]
        cost = (entry * qty * (config.cost_buy_pct + config.slippage_pct) / 100.0
                + exit_price * qty * (config.cost_sell_pct + config.slippage_exit_pct) / 100.0)
        pnl = (exit_price - entry) * qty - cost
        cash += pnl
        trades.append({
            "symbol": pos["symbol"], "qty": qty, "entry_price": entry,
            "entry_ts": pos["entry_ts"], "exit_price": exit_price,
            "exit_ts": new.index[-1].isoformat(timespec="seconds"),
            "reason": reason, "bars_held": bars,
            "pnl_rupees": round(pnl, 2), "pnl_pct": round(pnl / (entry * qty) * 100, 3),
            "context": ctx,
        })
        pos = None
        equity.append(cash)

    wins = [t for t in trades if t["pnl_rupees"] > 0]
    losses = [t for t in trades if t["pnl_rupees"] <= 0]
    gw = sum(t["pnl_rupees"] for t in wins)
    gl = abs(sum(t["pnl_rupees"] for t in losses))
    peak, mdd = 0.0, 0.0
    for v in equity:
        peak = max(peak, v)
        mdd = min(mdd, v - peak)
    total = cash
    return {
        "symbol": symbol.upper(),
        "capital": config.capital,
        "bars": len(df) - start,
        "trades": len(trades),
        "wins": len(wins),
        "win_rate": round(len(wins) / len(trades) * 100, 1) if trades else None,
        "profit_factor": round(gw / gl, 2) if gl else None,
        "net_pnl": round(total, 2),
        "return_pct": round(total / config.capital * 100, 2),
        "max_drawdown": round(mdd, 2),
        "avg_pnl_pct": round(sum(t["pnl_pct"] for t in trades) / len(trades), 3) if trades else None,
        "exit_reasons": {r: sum(1 for t in trades if t["reason"] == r)
                         for r in ("stop", "target", "horizon")},
        "equity": [round(v, 2) for v in equity],
        "trade_list": trades,
        "last_trades": trades[-20:],
    }


def mark_to_market(symbols=None) -> int:
    """Refresh ``last_price`` on open positions from live market data.

    Without this the book shows the entry price forever and every position reads
    as flat. Returns the number of positions updated.
    """
    from ..endpoints import market_data
    n = 0
    for r in _open_rows(status="OPEN"):
        if symbols and r["symbol"] not in symbols:
            continue
        try:
            df = market_data.to_frame(market_data.history(
                r["symbol"], period="3mo", interval="1d"))
            if df is None or not len(df):
                continue
            px = round(float(df["close"].iloc[-1]), 2)
            with _connect() as c:
                c.execute("UPDATE paper_positions SET last_price=? WHERE id=?", (px, r["id"]))
            r["last_price"] = px
            n += 1
        except Exception:      # noqa: BLE001 — one bad symbol must not break the book
            continue
    return n
