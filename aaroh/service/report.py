"""Markdown report generation for one symbol."""
from __future__ import annotations

from pathlib import Path

from .loop import LoopResult
from ..endpoints import market_data
from ..core.config import DATA_DIR
from ..models import Thesis

REPORT_DIR = DATA_DIR / "reports"


def build_report(
    thesis: Thesis,
    loop_result: LoopResult | None = None,
    news_items: list | None = None,
    lessons: list | None = None,
    backtest_summary: dict | None = None,
) -> str:
    L: list[str] = []
    L.append(f"# {thesis.symbol} — research report")
    L.append("")
    L.append(
        f"**{thesis.direction}** · confidence {thesis.confidence:.0f}% · "
        f"composite {thesis.composite:+.1f} · price {thesis.price:.2f}"
    )
    if loop_result:
        L.append(
            f"reasoning: **{loop_result.backend}** · {len(loop_result.iterations)} iteration(s) · "
            f"stopped: {loop_result.reason} · score {loop_result.starting_score:.2f} → "
            f"{loop_result.final_score:.2f}"
        )
        if loop_result.models:
            L.append(f"models used: {', '.join(loop_result.models)}")
    L.append("")

    if thesis.entry:
        L.append("## Levels")
        L.append("")
        L.append(f"| entry | stop | target | qty | risk |")
        L.append(f"|---|---|---|---|---|")
        L.append(
            f"| {thesis.entry:.2f} | {thesis.stop:.2f} | {thesis.target:.2f} | "
            f"{thesis.qty:.0f} | {thesis.risk_rupees:,.0f} |"
        )
        L.append("")

    if thesis.rationale:
        L.append("## Investment rationale")
        L.append("")
        L.append(thesis.rationale)
        L.append("")
    L.append("## Evidence")
    L.append("")
    for r in thesis.reasons or ["(none)"]:
        L.append(f"- **+** {r}")
    L.append("")
    L.append("## Bear case")
    L.append("")
    for c in thesis.contrarian or ["(none)"]:
        L.append(f"- **-** {c}")
    L.append("")

    L.append("## Indicators")
    L.append("")
    L.append("| indicator | value |")
    L.append("|---|---|")
    for k, v in thesis.indicators.items():
        L.append(f"| {k} | {v:.4f} |" if isinstance(v, float) else f"| {k} | {v} |")
    L.append("")

    if loop_result and loop_result.iterations:
        L.append("## Reasoning trace")
        L.append("")
        for it in loop_result.iterations:
            L.append(f"### Iteration {it.index} — score {it.score:.2f}")
            L.append("")
            L.append("Challenge:")
            for p in it.challenge.points:
                L.append(f"- {p}")
            L.append("")
            L.append("Verification:")
            for v in it.verifications:
                L.append(f"- **{v.status}** — {v.claim} ({v.detail})")
            L.append("")
            L.append(f"Risk: **{it.risk.verdict}** — {it.risk.detail}")
            L.append("")
            L.append(f"Revision: {it.revision.rationale or '(no change)'}")
            L.append("")

    if backtest_summary:
        L.append("## Backtest (net of costs)")
        L.append("")
        L.append("| split | trades | win rate | avg pnl | total return | max DD | profit factor |")
        L.append("|---|---|---|---|---|---|---|")
        for split in ("all", "in_sample", "out_of_sample"):
            m = backtest_summary.get(split) or {}
            if not m:
                continue
            L.append(
                f"| {split} | {m.get('trades', 0)} | {m.get('win_rate', '-')} | "
                f"{m.get('avg_pnl_pct', '-')} | {m.get('total_return_pct', '-')} | "
                f"{m.get('max_drawdown_pct', '-')} | {m.get('profit_factor', '-')} |"
            )
        L.append("")

    if news_items:
        L.append("## News")
        L.append("")
        for n in news_items[:8]:
            L.append(f"- {n.get('title', '')} — {n.get('source', '')}")
        L.append("")

    if lessons:
        L.append("## Lessons from past decisions")
        L.append("")
        for l in lessons:
            L.append(f"- {l}")
        L.append("")

    L.append("---")
    L.append("_Paper research only. No system guarantees profit._")
    L.append("")
    return "\n".join(L)


def write_report(content: str, symbol: str) -> Path:
    import datetime as dt

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f"{symbol.replace('/', '_')}_{dt.date.today().isoformat()}.md"
    path.write_text(content, encoding="utf-8")
    return path
