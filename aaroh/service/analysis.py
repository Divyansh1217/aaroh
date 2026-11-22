"""The analysis pipeline: data -> quality gate -> thesis -> regime -> loop -> risk -> receipt.

This is the single path the CLI and (later) the HTTP surface call. It exists
so the order of operations is written down once and cannot drift: bad data is
refused before scoring, a dead model layer degrades instead of crashing, the
portfolio gate runs before a receipt is issued, and every decision leaves a
receipt behind.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..core import learning, portfolio, quality, regime, signal
from ..core.config import Settings
from ..endpoints import market_data
from ..models import OrderReceipt, QualityReport, Regime, RiskLimits, Thesis, build_receipt
from ..service import report as report_mod  # noqa: F401  (kept for callers)
from ..service.loop import LoopResult, run_loop
from ..service.graph import run_graph


@dataclass
class AnalysisResult:
    symbol: str
    thesis: Thesis
    quality: QualityReport
    regime: Regime
    loop: LoopResult | None = None
    receipt: OrderReceipt | None = None
    decision_id: int | None = None
    flows: dict | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.quality.ok

    def as_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "ok": self.ok,
            "quality": self.quality.as_dict(),
            "regime": self.regime.as_dict(),
            "thesis": self.thesis.as_dict(),
            "loop": self.loop.as_dict() if self.loop else None,
            "receipt": self.receipt.as_dict() if self.receipt else None,
            "decision_id": self.decision_id,
            "flows": self.flows,
            "warnings": self.warnings,
        }


def analyse(
    symbol: str,
    settings: Settings,
    *,
    agents=None,
    run_reasoning: bool = True,
    include_news: bool = False,
    use_flows: bool = True,
    portfolio_state=None,
) -> AnalysisResult:
    symbol = symbol.upper()
    limits = RiskLimits.from_dict(settings.risk)
    warnings: list[str] = []

    rows = market_data.history(
        symbol, period=settings.market.get("period", "1y"),
        interval=settings.market.get("interval", "1d"),
    )
    meta = market_data.quote_meta(symbol)
    news_items = market_data.news(symbol) if (include_news or use_flows) else []
    df = market_data.to_frame(rows)

    report = quality.validate_series(symbol, df)
    if not report.ok:
        warnings.append(
            "data quality failed: " + "; ".join(f"{c.name} ({c.detail})" for c in report.failures)
        )

    flows = None
    alignment = None
    if use_flows:
        try:
            from ..core import flow_score
            from ..endpoints import flows as flows_ep

            alignment = flow_score.assess(
                flows_ep.volume_profile(df),
                flows_ep.news_sentiment(news_items),
                flows_ep.market_turnover(),
            )
            flows = alignment.as_dict()
        except Exception as e:  # noqa: BLE001 — flow is context, never a blocker
            warnings.append(f"flow check failed ({type(e).__name__}: {e})")

    thesis = signal.build_thesis(symbol, df, limits, meta, flows=alignment)
    if use_flows and alignment is not None:
        try:
            from . import entry as entry_mod
            pred = entry_mod.from_config(settings)
            if pred is not None and not pred(df, thesis):
                thesis.direction = "NEUTRAL"
                thesis.rationale += (" Refused: the configured entry conditions "
                                     f"({alignment.verdict}) are not met.")
                warnings.append(f"entry refused — flow verdict {alignment.verdict}")
        except Exception:
            pass
    reg = regime.classify(thesis.indicators)
    if not reg.tradeable:
        warnings.append(f"regime {reg.kind}: {reg.note}")

    loop = None
    if run_reasoning and agents is not None:
        try:
            engine = str(settings.reasoning.get("engine", "graph")).lower()
            runner = run_graph if engine == "graph" else run_loop
            loop = runner(
                symbol, thesis, limits, agents,
                max_iterations=int(settings.reasoning.get("max_iterations", 3)),
                improvement_threshold=float(settings.reasoning.get("improvement_threshold", 0.05)),
            )
            thesis = loop.thesis
        except Exception as e:
            warnings.append(f"reasoning loop failed ({type(e).__name__}: {e}); using deterministic thesis")
            loop = None

    if portfolio_state is not None and thesis.direction != "NEUTRAL" and thesis.qty and thesis.entry:
        ok, why = portfolio.gate_order(
            portfolio_state, symbol=symbol, qty=thesis.qty, price=thesis.entry,
            max_position_pct=limits.max_position_pct,
            max_total_pct=float(settings.risk.get("max_total_pct", 80.0)),
        )
        if not ok:
            warnings.append(f"portfolio gate: {why}")
            thesis.direction = "NEUTRAL"

    receipt = build_receipt(
        thesis, loop_result=loop,
        decision_id=None,  # set by the caller after the ledger write
        regime=reg.as_dict(),
    )

    return AnalysisResult(
        symbol=symbol, thesis=thesis, quality=report, regime=reg,
        loop=loop, receipt=receipt, flows=flows, warnings=warnings,
    )


def lessons_checklist() -> list[dict]:
    return learning.checklist()
