"""Learning engine: turn closed decisions into a mistake library.

The loop does not rewrite model weights. It writes structured lessons —
what was predicted, what the bear case said, what actually happened — and
feeds the active lessons back into the next research cycle as a checklist.
"""
from __future__ import annotations

import json

from . import ledger


def review(limit: int = 200) -> dict:
    """Compare recent closed decisions with their outcomes and extract lessons."""
    with ledger.connect() as db:
        rows = db.execute(
            """SELECT d.id, d.symbol, d.direction, d.confidence, d.composite,
                      d.thesis, d.indicators, o.pnl_pct, o.result
               FROM outcomes o JOIN decisions d ON d.id = o.decision_id
               ORDER BY o.id DESC LIMIT ?""",
            (limit,),
        ).fetchall()

    lessons: list[dict] = []
    for r in rows:
        try:
            thesis = json.loads(r["thesis"] or "{}")
        except Exception:
            thesis = {}
        contrarian = thesis.get("contrarian", []) or []
        reasons = thesis.get("reasons", []) or []
        lost = r["result"] == "loss"

        if lost and contrarian:
            lessons.append(
                {
                    "symbol": r["symbol"],
                    "kind": "bear_case_validated",
                    "lesson": (
                        f"On {r['symbol']} the trade lost {r['pnl_pct']}% and the thesis already "
                        f"carried {len(contrarian)} bearish point(s). Weight the contrarian list "
                        f"more heavily before entering."
                    ),
                    "source_decision_id": r["id"],
                }
            )
        elif lost and not contrarian:
            lessons.append(
                {
                    "symbol": r["symbol"],
                    "kind": "no_bear_case",
                    "lesson": (
                        f"On {r['symbol']} the trade lost {r['pnl_pct']}% and the thesis carried "
                        f"no bearish points. Require at least one documented bear case."
                    ),
                    "source_decision_id": r["id"],
                }
            )
        elif not lost and r["confidence"] is not None and r["confidence"] < 50:
            lessons.append(
                {
                    "symbol": r["symbol"],
                    "kind": "underconfident",
                    "lesson": (
                        f"On {r['symbol']} the trade won {r['pnl_pct']}% despite only "
                        f"{r['confidence']:.0f}% confidence. The signal was right and the "
                        f"conviction scoring may be too conservative."
                    ),
                    "source_decision_id": r["id"],
                }
            )
        elif lost and reasons:
            lessons.append(
                {
                    "symbol": r["symbol"],
                    "kind": "reason_invalidated",
                    "lesson": (
                        f"On {r['symbol']} the trade lost {r['pnl_pct']}%. The thesis relied on: "
                        f"{reasons[0]}. Re-check that claim type before trusting it again."
                    ),
                    "source_decision_id": r["id"],
                }
            )

    return {"closed": len(rows), "lessons": lessons[:20]}


def record(lessons: list[dict]) -> int:
    n = 0
    for l in lessons:
        ledger.add_lesson(
            l.get("symbol", ""),
            l.get("kind", "general"),
            l.get("lesson", ""),
            l.get("source_decision_id"),
        )
        n += 1
    return n


def checklist() -> list[str]:
    """Active lessons, formatted for injection into the research prompt."""
    return [f"- [{l['kind']}] {l['lesson']}" for l in ledger.active_lessons()]


def run_learning_pass() -> dict:
    result = review()
    written = record(result["lessons"])
    return {"reviewed": result["closed"], "new_lessons": written, "active": len(checklist())}
