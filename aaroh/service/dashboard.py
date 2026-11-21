"""Dashboard data layer.

Everything a frontend needs, built in one place so the HTTP routes stay thin
and the payloads are stable. Read-only: nothing here trades, logs or calls a
model. Expensive market-data reads are cached for a few minutes.

Payloads are plain dicts so they serialise straight to JSON.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from ..core import ledger, portfolio, quality, regime, signal
from ..core.config import DATA_DIR, Settings
from ..endpoints import market_data
from ..endpoints.gateway import AUDIT_DIR

RECEIPT_DIR = DATA_DIR / "receipts"
_CACHE_TTL = 300.0


class DashboardData:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings.load()
        self._symbol_cache: dict[str, tuple[float, dict]] = {}

    # -- helpers -----------------------------------------------------------
    def _series(self, symbol: str) -> dict:
        """Cached per-symbol market data + thesis + quality + regime."""
        now = time.time()
        hit = self._symbol_cache.get(symbol)
        if hit and now - hit[0] < _CACHE_TTL:
            return hit[1]
        rows = market_data.history(
            symbol, period=self.settings.market.get("period", "1y"),
            interval=self.settings.market.get("interval", "1d"),
        )
        df = market_data.to_frame(rows)
        meta = market_data.quote_meta(symbol)
        limits = signal.RiskLimits.from_dict(self.settings.risk)
        thesis = signal.build_thesis(symbol, df, limits, meta)
        rep = quality.validate_series(symbol, df)
        reg = regime.classify(thesis.indicators)
        payload = {
            "thesis": thesis.as_dict(),
            "quality": rep.as_dict(),
            "regime": reg.as_dict(),
            "meta": {
                "name": meta.get("longName"),
                "price": meta.get("regularMarketPrice"),
                "currency": meta.get("currency"),
                "exchange": meta.get("fullExchangeName") or meta.get("exchange"),
            },
        }
        self._symbol_cache[symbol] = (now, payload)
        return payload

    # -- payloads ----------------------------------------------------------
    def health(self) -> dict:
        return {
            "ok": True,
            "version": _version(),
            "market": self.settings.market,
            "watchlist": len(self.settings.watchlist),
            "gateway": {
                "requests_per_minute": (self.settings.gateway or {}).get("requests_per_minute", 20),
                "audit_log": str(AUDIT_DIR / "audit.jsonl"),
            },
        }

    def summary(self) -> dict:
        limits = signal.RiskLimits.from_dict(self.settings.risk)
        st = portfolio.state_from_ledger(limits.capital)
        stats = ledger.stats()
        today = time.strftime("%Y-%m-%d")
        today_decisions = [d for d in ledger.list_decisions(limit=200)
                           if str(d.get("ts", "")).startswith(today)]
        return {
            "capital": limits.capital,
            "open_positions": len(st.positions),
            "notional": round(st.notional(), 2),
            "exposure_pct": round(st.exposure_pct(), 2),
            "concentration_pct": round(st.concentration(), 2),
            "decisions_today": len(today_decisions),
            "open_decisions": len(ledger.open_decisions()),
            "closed_trades": stats["closed_trades"],
            "win_rate": stats["win_rate"],
            "avg_pnl_pct": stats["avg_pnl_pct"],
            "lessons_active": len(ledger.active_lessons()),
            "gateway_calls": self.gateway()["calls_total"],
            "equity": ledger.equity_curve()[-1]["equity"] if ledger.equity_curve() else 100.0,
            "regime": self._regime_summary(),
        }

    def _regime_summary(self) -> dict:
        counts = {}
        for sym in self.settings.watchlist:
            try:
                k = self._series(sym)["regime"]["kind"]
                counts[k] = counts.get(k, 0) + 1
            except Exception:
                counts["unknown"] = counts.get("unknown", 0) + 1
        return counts

    def watchlist(self) -> dict:
        rows = []
        for sym in self.settings.watchlist:
            try:
                d = self._series(sym)
                t = d["thesis"]
                rows.append({
                    "symbol": sym,
                    "name": d["meta"].get("name"),
                    "price": t["price"],
                    "direction": t["direction"],
                    "composite": t["composite"],
                    "confidence": t["confidence"],
                    "decision_score": signal.decision_score_from_dict(t),
                    "rsi": t["indicators"].get("rsi14"),
                    "vol_ratio": t["indicators"].get("vol_ratio"),
                    "regime": d["regime"]["kind"],
                    "quality_ok": d["quality"]["ok"],
                    "rationale": t["rationale"],
                })
            except Exception as e:
                rows.append({"symbol": sym, "error": f"{type(e).__name__}: {e}"})
        rows.sort(key=lambda r: r.get("composite", -99), reverse=True)
        return {"count": len(rows), "rows": rows}

    def symbol(self, symbol: str) -> dict:
        return {"symbol": symbol.upper(), **self._series(symbol.upper())}

    def signals(self) -> dict:
        """Open decisions enriched with their thesis and receipt."""
        out = []
        for d in ledger.open_decisions():
            out.append({
                "decision_id": d["id"],
                "ts": d["ts"],
                "symbol": d["symbol"],
                "direction": d["direction"],
                "entry": d["entry"],
                "stop": d["stop"],
                "target": d["target"],
                "qty": d["qty"],
                "risk_rupees": d["risk_rupees"],
                "backend": d.get("backend"),
                "models": json.loads(d["models"]) if d.get("models") else [],
                "receipt": self.receipt_for_decision(d["id"]),
            })
        return {"count": len(out), "signals": out}

    def decisions(self, *, status: str | None = None, symbol: str | None = None,
                  limit: int = 50) -> dict:
        rows = ledger.list_decisions(status=status, symbol=symbol, limit=limit)
        return {"count": len(rows), "decisions": rows}

    def decision(self, decision_id: int) -> dict:
        d = ledger.get_decision(decision_id)
        if d is None:
            raise KeyError(decision_id)
        d["receipt"] = self.receipt_for_decision(decision_id)
        return d

    # -- receipts ----------------------------------------------------------
    def _receipt_files(self) -> list[Path]:
        if not RECEIPT_DIR.exists():
            return []
        return sorted(RECEIPT_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)

    def receipts(self, limit: int = 50) -> dict:
        out = []
        for p in self._receipt_files()[:limit]:
            try:
                out.append(json.loads(p.read_text(encoding="utf-8")))
            except Exception:
                continue
        return {"count": len(out), "receipts": out}

    def receipt(self, receipt_id: str) -> dict | None:
        p = RECEIPT_DIR / f"{receipt_id}.json"
        if not p.exists():
            return None
        return json.loads(p.read_text(encoding="utf-8"))

    def receipt_for_decision(self, decision_id: int) -> dict | None:
        for r in self.receipts(limit=500)["receipts"]:
            if r.get("decision_id") == decision_id:
                return r
        return None

    # -- performance -------------------------------------------------------
    def outcomes(self, limit: int = 50) -> dict:
        rows = ledger.list_outcomes(limit=limit)
        return {"count": len(rows), "outcomes": rows}

    def performance(self) -> dict:
        stats = ledger.stats()
        curve = ledger.equity_curve()
        return {**stats, "equity_curve": curve}

    def portfolio(self) -> dict:
        limits = signal.RiskLimits.from_dict(self.settings.risk)
        st = portfolio.state_from_ledger(limits.capital)
        return {
            **st.as_dict(),
            "limits": {
                "max_position_pct": limits.max_position_pct,
                "risk_per_trade_pct": limits.risk_per_trade_pct,
                "max_total_pct": float(self.settings.risk.get("max_total_pct", 80.0)),
                "max_daily_loss_pct": st.max_daily_loss_pct,
            },
        }

    # -- operations --------------------------------------------------------
    def gateway(self, tail: int = 25) -> dict:
        path = AUDIT_DIR / "audit.jsonl"
        if not path.exists():
            return {"calls_total": 0, "tail": [], "verdicts": {}}
        lines = path.read_text(encoding="utf-8").strip().splitlines()
        recs = []
        verdicts: dict[str, int] = {}
        for ln in lines:
            try:
                r = json.loads(ln)
            except Exception:
                continue
            verdicts[r.get("verdict", "?")] = verdicts.get(r.get("verdict", "?"), 0) + 1
            recs.append(r)
        return {"calls_total": len(recs), "verdicts": verdicts, "tail": recs[-tail:]}

    def lessons(self) -> dict:
        rows = ledger.active_lessons()
        return {"count": len(rows), "lessons": rows}


def _version() -> str:
    try:
        from .. import __version__
        return __version__
    except Exception:
        return "0.0.0"
