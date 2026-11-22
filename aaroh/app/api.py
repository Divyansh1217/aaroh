"""API data layer — everything a dashboard needs, as plain JSON-able dicts.

This module has no web framework in it. It reads the ledger, the market-data
endpoints and the analysis pipeline and returns dictionaries, so the same
functions back the HTTP surface, the CLI and the tests.
"""
from __future__ import annotations

import datetime as dt
import time

import json
from pathlib import Path

from ..core import backtest as bt
from ..core import learning, ledger, portfolio, quality, regime, signal
from ..core.config import DATA_DIR, Settings
from ..endpoints import market_data
from ..endpoints.gateway import AUDIT_DIR
from ..models import build_receipt


def _load_settings() -> Settings:
    return Settings.load()


def _limits(s: Settings) -> signal.RiskLimits:
    return signal.RiskLimits.from_dict(s.risk)


def _symbol_df(symbol: str, s: Settings | None = None, period: str | None = None):
    s = s or _load_settings()
    return market_data.to_frame(market_data.history(
        symbol, period=period or s.market.get("period", "1y"), interval="1d"
    ))


# --------------------------------------------------------------------------
# top level
# --------------------------------------------------------------------------

def overview() -> dict:
    s = _load_settings()
    limits = _limits(s)
    st = portfolio.state_from_ledger(limits.capital)
    stats = ledger.stats()
    return {
        "market": s.market,
        "watchlist": s.watchlist,
        "risk": s.risk,
        "router": {
            "base_url": s.router.base_url,
            "default_model": s.router.default_model,
            "tasks": s.router.tasks,
            "otpm_budget": s.router.otpm_budget,
        },
        "gateway": s.gateway,
        "capital": limits.capital,
        "portfolio": st.as_dict(),
        "stats": stats,
        "lessons": len(learning.checklist()),
        "receipts": _count_dir(DATA_DIR / "receipts"),
        "reports": _count_dir(DATA_DIR / "reports"),
        "gateway_calls": _count_lines(AUDIT_DIR / "audit.jsonl"),
    }


def _count_dir(d: Path) -> int:
    return len([p for p in d.iterdir() if p.is_file()]) if d.exists() else 0


def _count_lines(p: Path) -> int:
    if not p.exists():
        return 0
    try:
        return sum(1 for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip())
    except Exception:
        return 0


def watchlist_scan() -> list[dict]:
    s = _load_settings()
    limits = _limits(s)
    rows = []
    for sym in s.watchlist:
        try:
            df = _symbol_df(sym, s)
            t = signal.build_thesis(sym, df, limits)
            q = quality.validate_series(sym, df)
            rg = regime.classify(t.indicators)
            rows.append({
                "symbol": sym,
                "price": t.price,
                "direction": t.direction,
                "composite": round(t.composite, 2),
                "confidence": round(t.confidence, 1),
                "decision_score": signal.decision_score(t),
                "rsi14": round(t.indicators.get("rsi14", 0.0), 1),
                "vol_ratio": round(t.indicators.get("vol_ratio", 0.0), 2),
                "ann_vol_pct": round(t.indicators.get("ann_vol_pct", 0.0), 1),
                "regime": rg.as_dict(),
                "data_ok": q.ok,
                "rationale": t.rationale,
            })
        except Exception as e:
            rows.append({"symbol": sym, "error": f"{type(e).__name__}: {e}"})
    rows.sort(key=lambda r: r.get("composite", -99), reverse=True)
    return rows


# --------------------------------------------------------------------------
# per symbol
# --------------------------------------------------------------------------

def _base_symbol(symbol: str, s: Settings | None = None, period: str | None = None) -> dict:
    s = s or _load_settings()
    limits = _limits(s)
    symbol = symbol.upper()
    df = _symbol_df(symbol, s, period)
    meta = market_data.quote_meta(symbol)
    t = signal.build_thesis(symbol, df, limits, meta)
    q = quality.validate_series(symbol, df)
    rg = regime.classify(t.indicators)
    receipt = build_receipt(t, regime=rg.as_dict())
    flows = None
    try:
        from ..endpoints import flows as flows_ep
        from ..core import flow_score
        alignment = flow_score.assess(
            flows_ep.volume_profile(df),
            flows_ep.news_sentiment(market_data.news(symbol)[:8]),
            flows_ep.market_turnover(),
        )
        flows = alignment.as_dict()
        t = signal.build_thesis(symbol, df, limits, meta, flows=alignment)
        receipt = build_receipt(t, regime=rg.as_dict())
    except Exception:
        flows = None
    return {
        "symbol": symbol,
        "thesis": t.as_dict(),
        "flows": flows,
        "flow_sources": {
            "volume": "yahoo (NSE delivery quantity unavailable)",
            "market_turnover": "nseindia.com/api/market-turnover",
            "fii_dii": "unavailable — NSE does not expose it to a plain client",
        },
        "indicators": {k: (round(v, 4) if isinstance(v, float) else v)
                       for k, v in t.indicators.items()},
        "quality": q.as_dict(),
        "regime": rg.as_dict(),
        "receipt": receipt.as_dict(),
        "meta": {k: meta.get(k) for k in
                 ("longName", "currency", "regularMarketPrice", "fiftyTwoWeekHigh",
                  "fiftyTwoWeekLow", "marketCap", "trailingPE")},
        "news": market_data.news(symbol)[:8],
    }


def symbol_detail(symbol: str) -> dict:
    return _base_symbol(symbol)


def symbol_quality(symbol: str) -> dict:
    s = _load_settings()
    df = _symbol_df(symbol, s)
    return quality.validate_series(symbol.upper(), df).as_dict()


def symbol_regime(symbol: str) -> dict:
    s = _load_settings()
    df = _symbol_df(symbol, s)
    t = signal.build_thesis(symbol.upper(), df, _limits(s))
    return regime.classify(t.indicators).as_dict()


def symbol_receipt(symbol: str) -> dict:
    return _base_symbol(symbol)["receipt"]


def symbol_backtest(symbol: str) -> dict:
    s = _load_settings()
    res = bt.backtest(
        symbol.upper(), _limits(s),
        period=s.backtest.get("period", "3y"),
        cost_buy_pct=float(s.backtest.get("cost_buy_pct", 0.1366)),
    cost_sell_pct=float(s.backtest.get("cost_sell_pct", 0.1246)),
        slippage_pct=float(s.backtest.get("slippage_pct", 0.10)),
        horizon=int(s.backtest.get("horizon", 20)),
    )
    return res.summary()


def symbol_indicators(symbol: str) -> dict:
    s = _load_settings()
    df = _symbol_df(symbol, s)
    t = signal.build_thesis(symbol.upper(), df, _limits(s))
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in t.indicators.items()}


# --------------------------------------------------------------------------
# ledger
# --------------------------------------------------------------------------

def decisions(status: str | None = None) -> list[dict]:
    if status == "open":
        rows = ledger.open_decisions()
    else:
        with ledger.connect() as db:
            rows = [dict(r) for r in db.execute(
                "SELECT * FROM decisions ORDER BY id DESC LIMIT 500")]
    return rows


def decision_detail(decision_id: int) -> dict:
    with ledger.connect() as db:
        row = db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
        if not row:
            raise LookupError(f"no decision {decision_id}")
        d = dict(row)
        d["outcome"] = db.execute(
            "SELECT * FROM outcomes WHERE decision_id=?", (decision_id,)
        ).fetchone()
        d["outcome"] = dict(d["outcome"]) if d["outcome"] else None
    for key in ("thesis", "indicators", "reasoning"):
        if d.get(key):
            try:
                d[key] = json.loads(d[key])
            except Exception:
                pass
    return d


def close_decision(decision_id: int, price: float, note: str = "") -> dict:
    return ledger.close_decision(decision_id, price, note)


def stats() -> dict:
    return ledger.stats()


def lessons() -> list[dict]:
    return learning.checklist()


def runs(limit: int = 50) -> list[dict]:
    with ledger.connect() as db:
        return [dict(r) for r in db.execute(
            "SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,))]


def portfolio_state() -> dict:
    s = _load_settings()
    return portfolio.state_from_ledger(float(s.risk.get("capital", 1_000_000))).as_dict()


# --------------------------------------------------------------------------
# operations / audit / artefacts
# --------------------------------------------------------------------------

def gateway_audit(tail: int = 100) -> list[dict]:
    p = AUDIT_DIR / "audit.jsonl"
    if not p.exists():
        return []
    lines = [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
    out = []
    for ln in lines[-tail:]:
        try:
            out.append(json.loads(ln))
        except Exception:
            continue
    return out


def reports_list() -> list[dict]:
    d = DATA_DIR / "reports"
    if not d.exists():
        return []
    return [
        {"name": p.name, "path": str(p), "size": p.stat().st_size,
         "modified": p.stat().st_mtime}
        for p in sorted(d.glob("*.md"), key=lambda x: x.stat().st_mtime, reverse=True)
    ]


def receipts_list() -> list[dict]:
    d = DATA_DIR / "receipts"
    if not d.exists():
        return []
    out = []
    for p in sorted(d.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        out.append({
            "receipt_id": rec.get("receipt_id"), "ts": rec.get("ts"),
            "symbol": rec.get("symbol"), "direction": rec.get("direction"),
            "composite": rec.get("composite"), "decision_score": rec.get("decision_score"),
            "rationale": rec.get("rationale"), "path": str(p.with_suffix(".txt")),
        })
    return out


# --------------------------------------------------------------------------
# live paper trading
# --------------------------------------------------------------------------

def paper_summary() -> dict:
    s = _load_settings()
    from ..core import paper
    paper.mark_to_market()
    cfg = paper.PaperConfig.from_settings(s)
    return paper.summary(float(s.risk.get("capital", 1_000_000)), cfg.cost_sell_pct)


def paper_positions(status: str = "OPEN") -> list[dict]:
    from ..core import paper
    if status == "OPEN":
        paper.mark_to_market()
    return paper.positions(status=status)


def paper_replay(symbol: str) -> dict:
    s = _load_settings()
    from ..core import paper
    limits = _limits(s)
    df = _symbol_df(symbol, s, s.backtest.get("period", "3y"))
    return paper.replay(symbol.upper(), df, limits, paper.PaperConfig.from_settings(s))


def paper_sync() -> dict:
    """One live pass over the watchlist. Paper only — no order is placed."""
    s = _load_settings()
    from ..core import paper
    limits = _limits(s)
    cfg = paper.PaperConfig.from_settings(s)
    tr = paper.PaperTracker(limits, cfg)
    out = []
    for sym in s.watchlist:
        try:
            df = _symbol_df(sym, s)
        except Exception as e:
            out.append({"symbol": sym, "error": f"{type(e).__name__}: {e}"})
            continue
        out.append(tr.sync(sym, df))
    return {"actions": out, "summary": paper.summary(limits.capital, cfg.cost_sell_pct)}


def paper_close(position_id: int, price: float, reason: str = "manual") -> dict:
    s = _load_settings()
    from ..core import paper
    tr = paper.PaperTracker(_limits(s), paper.PaperConfig.from_settings(s))
    return tr.close(position_id, price, reason)


def health() -> dict:
    s = _load_settings()
    gw = None
    probe = {"ok": False}
    try:
        from ..endpoints.gateway import AIGateway, GatewayConfig
        from ..endpoints.llm import OmniRouteClient
        client = OmniRouteClient.from_config(s.router)
        gw = AIGateway(client, config=GatewayConfig())
        probe = gw.probe()
    except Exception as e:
        probe = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    return {
        "status": "ok" if probe.get("ok") else "degraded",
        "router": probe,
        "watchlist": len(s.watchlist),
        "lessons": len(learning.checklist()),
        "receipts": _count_dir(DATA_DIR / "receipts"),
        "gateway_calls": _count_lines(AUDIT_DIR / "audit.jsonl"),
    }


def symbol_history(symbol: str, period: str = "1y") -> dict:
    """Daily OHLCV for charts. Cached upstream; capped to keep the payload sane."""
    s = _load_settings()
    df = _symbol_df(symbol, s, period)
    if df is None or not len(df):
        return {"symbol": symbol.upper(), "period": period, "bars": []}
    df = df.tail(500)
    bars = []
    for ts, r in df.iterrows():
        try:
            bars.append({
                "t": ts.strftime("%Y-%m-%d") if hasattr(ts, "strftime") else str(ts)[:10],
                "o": round(float(r["open"]), 2), "h": round(float(r["high"]), 2),
                "l": round(float(r["low"]), 2), "c": round(float(r["close"]), 2),
                "v": int(float(r.get("volume") or 0)),
            })
        except Exception:      # noqa: BLE001 — one bad bar must not kill the series
            continue
    return {"symbol": symbol.upper(), "period": period, "bars": bars}


def benchmark(period: str = "3y") -> list[dict]:
    """Buy-and-hold the index — the comparison that decides everything."""
    from ..core import benchmark as bm
    return bm.run(period=period)


def paper_equity() -> dict:
    """Portfolio value over time: capital + realised, then marked to market.

    A step curve of closed trades is the honest series here — we do not invent
    daily marks we did not record.
    """
    from ..core import paper as _paper
    s = _load_settings()
    cfg = _paper.PaperConfig.from_settings(s)
    closed = _paper.positions(status="CLOSED")
    pts, cash = [], float(cfg.capital)
    for r in sorted(closed, key=lambda x: x.get("exit_ts") or ""):
        cash += float(r.get("pnl_rupees") or 0)
        ts = (r.get("exit_ts") or "")[:10]
        if ts:
            pts.append({"t": ts, "v": round(cash, 2)})

    open_rows = _paper.positions(status="OPEN")
    unreal = 0.0
    for r in open_rows:
        try:
            df = _symbol_df(r["symbol"], s)
            last = float(df["close"].iloc[-1]) if df is not None and len(df) else float(r["entry_price"])
        except Exception:      # noqa: BLE001 — fall back to the stored price
            last = float(r.get("last_price") or r["entry_price"])
        unreal += (last - float(r["entry_price"])) * float(r["qty"])
        unreal -= last * float(r["qty"]) * cfg.cost_sell_pct / 100.0

    today = dt.date.today().isoformat()
    if pts:
        pts[-1] = {"t": today, "v": round(pts[-1]["v"] + unreal, 2)}
    elif open_rows:
        pts.append({"t": today, "v": round(cash + unreal, 2)})
    return {"capital": float(cfg.capital), "equity": pts,
            "unrealised": round(unreal, 2), "open": len(open_rows)}
_SIM_TTL = 7 * 24 * 3600.0          # a week; this is a backtest, it does not change daily
_SIM_CACHE = {"at": 0.0, "rows": None}


def _cache_get(key: str):
    from ..core import db
    try:
        with db.connect() as c:
            c.execute("CREATE TABLE IF NOT EXISTS kv_cache "
                      "(key TEXT PRIMARY KEY, value TEXT, ts TEXT)")
            r = c.execute("SELECT value FROM kv_cache WHERE key=?", (key,)).fetchone()
        return json.loads(r["value"]) if r else None
    except Exception:      # noqa: BLE001 — a cache miss must never break the view
        return None


def _cache_set(key: str, value) -> None:
    from ..core import db
    try:
        with db.connect() as c:
            c.execute("CREATE TABLE IF NOT EXISTS kv_cache "
                      "(key TEXT PRIMARY KEY, value TEXT, ts TEXT)")
            c.execute("DELETE FROM kv_cache WHERE key=?", (key,))
            c.execute("INSERT INTO kv_cache (key,value,ts) VALUES (?,?,?)",
                      (key, json.dumps(value, default=str), dt.datetime.now().isoformat()))
    except Exception:      # noqa: BLE001 — caching is best-effort
        pass


def simulation() -> list[dict]:
    """Three-year walk-forward simulation per watchlist name, net of real costs.

    This is the system's actual evidence. It is a backtest, and it is labelled
    as one — it is not presented as a live portfolio.
    """
    import time
    now = time.time()
    if _SIM_CACHE["rows"] is not None and now - _SIM_CACHE["at"] < _SIM_TTL:
        return _SIM_CACHE["rows"]

    cached = _cache_get("simulation")
    if cached is not None:
        _SIM_CACHE["rows"], _SIM_CACHE["at"] = cached, now
        return cached

    from ..core import paper
    from ..service import entry as entry_mod
    s = _load_settings()
    limits = _limits(s)
    cfg = paper.PaperConfig.from_settings(s)
    pred = entry_mod.from_config(s)
    rows = []
    for sym in (s.watchlist or []):
        try:
            df = _symbol_df(sym, s, s.backtest.get("period", "3y"))
            r = paper.replay(sym, df, limits, cfg, entry_ok=pred)
            rows.append({
                "symbol": sym.upper(),
                "trades": r.get("trades"),
                "return_pct": r.get("return_pct"),
                "profit_factor": r.get("profit_factor"),
                "win_rate": r.get("win_rate"),
                "max_drawdown_pct": r.get("max_drawdown_pct"),
                "bars": r.get("bars"),
                "equity": r.get("equity"),
            })
        except Exception as e:      # noqa: BLE001 — one bad symbol must not kill the table
            rows.append({"symbol": sym.upper(), "error": f"{type(e).__name__}: {e}"})
    _SIM_CACHE["rows"], _SIM_CACHE["at"] = rows, now
    _cache_set("simulation", rows)
    return rows


def scenario(start: str | None = None, end: str | None = None,
             symbols: str | None = None) -> dict:
    """Point-in-time portfolio simulation over a historical window."""
    from ..core import scenario as sc_mod
    from ..core import signal as sig
    from ..service import entry as entry_mod
    s = _load_settings()
    cfg = sc_mod.ScenarioConfig.from_settings(s)
    if start:
        cfg.start = start
    if end:
        cfg.end = end
    cfg.symbols = ([x.strip().upper() for x in symbols.split(",") if x.strip()]
                   if symbols else list(s.watchlist))

    key = f"scenario:{cfg.start}:{cfg.end}:{','.join(cfg.symbols)}"
    hit = _cache_get(key)
    if hit is not None:
        return hit

    limits = sig.RiskLimits.from_dict(s.risk)
    pred = entry_mod.from_config(s)

    def data_fn(sym):
        return market_data.to_frame(market_data.history(sym, period="5y", interval="1d"))

    idx = market_data.to_frame(market_data.history("^NSEI", period="5y", interval="1d"))
    out = sc_mod.run(cfg.symbols, cfg, limits, pred, data_fn, index_df=idx)
    _cache_set(key, out)
    return out


def live() -> dict:
    """The agent's reaction to the live market, rule by rule.

    For every watchlist name: what it scores, what the gate checks, which check
    failed, and whether it would act. This is the difference between "the agent
    did nothing" and "the agent declined for these reasons".
    """
    from ..core import flow_score, regime, signal
    from ..endpoints import flows as fe
    from ..service import entry as entry_mod
    s = _load_settings()
    limits = _limits(s)
    flags = s.backtest or {}
    rows = []
    for sym in (s.watchlist or []):
        sym = sym.upper()
        try:
            df = _symbol_df(sym, s)
            thesis = signal.build_thesis(sym, df, limits)
        except Exception as e:      # noqa: BLE001 — one bad name must not kill the page
            rows.append({"symbol": sym, "error": f"{type(e).__name__}: {e}"})
            continue

        rg = regime.classify(thesis.indicators)
        try:
            profile = fe.volume_profile(df)
            flow = fe.assess_safe(profile)
        except Exception:          # noqa: BLE001
            profile, flow = None, None

        checks = [
            {"rule": "trending regime", "on": bool(flags.get("require_trending")),
             "passed": rg.kind == "trending", "seen": rg.kind},
            {"rule": "flow accumulation", "on": bool(flags.get("require_flow_accumulation")),
             "passed": flow == "accumulation", "seen": flow or "unavailable"},
            {"rule": "score threshold", "on": True,
             "passed": thesis.direction == "BUY", "seen": f"{thesis.direction} {thesis.composite:+.1f}"},
        ]
        failed = [c["rule"] for c in checks if c["on"] and not c["passed"]]
        last = float(df["close"].iloc[-1]) if df is not None and len(df) else None
        prev = float(df["close"].iloc[-2]) if df is not None and len(df) > 1 else None
        rows.append({
            "symbol": sym,
            "price": last,
            "change_pct": round((last / prev - 1) * 100, 2) if last and prev else None,
            "direction": thesis.direction,
            "composite": thesis.composite,
            "confidence": thesis.confidence,
            "rsi14": thesis.indicators.get("rsi14"),
            "vol_ratio": thesis.indicators.get("vol_ratio"),
            "regime": rg.as_dict() if hasattr(rg, "as_dict") else {"kind": rg.kind},
            "flow": flow,
            "checks": checks,
            "would_trade": not failed,
            "declined_for": failed,
            "plan": None if failed else {
                "entry": last, "stop": thesis.stop, "target": thesis.target,
                "qty": thesis.qty, "risk_rupees": thesis.risk_rupees,
            },
            "as_of": str(df.index[-1].date()) if df is not None and len(df) else None,
        })
    acted = [r for r in rows if r.get("would_trade")]
    return {
        "as_of": max((r.get("as_of") or "" for r in rows), default=None),
        "acted": len(acted), "declined": len(rows) - len(acted),
        "rows": rows,
    }


_MODEL_CACHE = {"at": 0.0, "key": None, "rows": None}
_MODEL_TTL = 86400          # the model is retrained once a day, not per page load


def model_cached(period: str = "5y") -> dict | None:
    """The cached report, or None when it has not been trained yet."""
    cached = _cache_get(f"model:{period}")
    if cached is not None:
        _MODEL_CACHE.update(at=time.time(), key=f"model:{period}", rows=cached)
    return cached


def model_report(period: str = "5y") -> dict:
    """Walk-forward evaluation of the prediction model. Honest by construction.

    Training is slow — roughly a hundred forest fits per name — so this runs as
    a background job and the result is cached in the database for a day, the
    same way /api/simulation is. A synchronous request would outlive a free-tier
    instance.
    """
    from ..core import ml_model

    s = _load_settings()
    frames = {}
    for sym in (s.watchlist or []):
        try:
            frames[sym] = _symbol_df(sym, s, period=period)
        except Exception as e:              # noqa: BLE001
            return {"error": f"{sym}: {type(e).__name__}: {e}"}
    if not frames:
        return {"error": "no data"}
    res = ml_model.evaluate(frames, log=False)
    if not res.get("n_scored"):
        errs = [f"{r['symbol']}: {r['error']}" for r in res.get("symbols", [])
                if "error" in r]
        return {"error": ("not enough history to score — need at least "
                          f"{ml_model.TRAIN_BLOCK + ml_model.TEST_BLOCK} bars "
                          f"({errs[0] if errs else 'no scored bars'})")}

    for r in res.get("symbols", []):
        r.pop("predictions", None)
        r.pop("actuals", None)
    _cache_set(f"model:{period}", res)
    _MODEL_CACHE.update(at=time.time(), key=f"model:{period}", rows=res)
    return res
