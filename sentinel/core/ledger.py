"""Decision ledger, reasoning runs, outcomes and lessons (SQLite).

Every thesis is logged before any simulated action. Outcomes are recorded
later so the system can measure whether its edge is real — the feedback loop
is the whole point. The ``lessons`` table is the mistake library the learning
engine reads back into later research.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .config import DATA_DIR
from . import db as _db
from .db import connect as _db_connect

DB_PATH = DATA_DIR / "sentinel.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    symbol        TEXT NOT NULL,
    direction     TEXT NOT NULL,
    confidence    REAL,
    composite     REAL,
    entry         REAL,
    stop          REAL,
    target        REAL,
    qty           REAL,
    risk_rupees   REAL,
    thesis        TEXT,
    indicators    TEXT,
    reasoning     TEXT,
    evidence_score REAL,
    backend       TEXT,
    models        TEXT,
    status        TEXT DEFAULT 'open'
);
CREATE TABLE IF NOT EXISTS outcomes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id INTEGER NOT NULL REFERENCES decisions(id),
    exit_ts     TEXT,
    exit_price  REAL,
    pnl_pct     REAL,
    result      TEXT,
    note        TEXT
);
CREATE TABLE IF NOT EXISTS lessons (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    ts                 TEXT,
    symbol             TEXT,
    kind               TEXT,
    lesson             TEXT,
    source_decision_id INTEGER,
    active             INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    ts               TEXT,
    symbol           TEXT,
    iterations       INTEGER,
    backend          TEXT,
    models           TEXT,
    final_direction  TEXT,
    final_confidence REAL,
    evidence_score   REAL,
    duration_ms      INTEGER
);
CREATE INDEX IF NOT EXISTS idx_decisions_symbol ON decisions(symbol);
CREATE INDEX IF NOT EXISTS idx_outcomes_decision ON outcomes(decision_id);
CREATE INDEX IF NOT EXISTS idx_lessons_active ON lessons(active);
"""


def connect():
    """SQLite locally, Postgres when DATABASE_URL is set."""
    db = _db_connect(DB_PATH)
    db.executescript(_SCHEMA)
    return db


def log_decision(
    thesis,
    *,
    reasoning: dict | None = None,
    evidence_score: float | None = None,
    backend: str = "rule-based",
    models: list[str] | None = None,
) -> int:
    with connect() as db:
        cur = db.execute(
            """INSERT INTO decisions
               (ts, symbol, direction, confidence, composite, entry, stop, target,
                qty, risk_rupees, thesis, indicators, reasoning, evidence_score,
                backend, models)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                dt.datetime.now().isoformat(timespec="seconds"),
                thesis.symbol,
                thesis.direction,
                thesis.confidence,
                thesis.composite,
                thesis.entry,
                thesis.stop,
                thesis.target,
                thesis.qty,
                thesis.risk_rupees,
                json.dumps(thesis.as_dict()),
                json.dumps(thesis.indicators),
                json.dumps(reasoning) if reasoning else None,
                evidence_score,
                backend,
                json.dumps(models or []),
            ),
        )
        return int(cur.lastrowid)


def log_run(
    symbol: str,
    *,
    iterations: int,
    backend: str,
    models: list[str],
    final_direction: str,
    final_confidence: float,
    evidence_score: float,
    duration_ms: int,
) -> int:
    with connect() as db:
        cur = db.execute(
            """INSERT INTO runs
               (ts, symbol, iterations, backend, models, final_direction,
                final_confidence, evidence_score, duration_ms)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                dt.datetime.now().isoformat(timespec="seconds"),
                symbol,
                iterations,
                backend,
                json.dumps(models),
                final_direction,
                final_confidence,
                evidence_score,
                duration_ms,
            ),
        )
        return int(cur.lastrowid)


def close_decision(decision_id: int, exit_price: float, note: str = "") -> dict:
    with connect() as db:
        row = db.execute(
            "SELECT entry, direction FROM decisions WHERE id=?", (decision_id,)
        ).fetchone()
        if not row:
            raise ValueError(f"no decision {decision_id}")
        entry, direction = row
        pnl_pct = (exit_price - entry) / entry * 100
        if direction == "SELL":
            pnl_pct = -pnl_pct
        db.execute("UPDATE decisions SET status='closed' WHERE id=?", (decision_id,))
        db.execute(
            "INSERT INTO outcomes (decision_id, exit_ts, exit_price, pnl_pct, result, note) "
            "VALUES (?,?,?,?,?,?)",
            (
                decision_id,
                dt.datetime.now().isoformat(timespec="seconds"),
                exit_price,
                round(pnl_pct, 2),
                "win" if pnl_pct > 0 else "loss",
                note,
            ),
        )
        return {"decision_id": decision_id, "pnl_pct": round(pnl_pct, 2), "result": "win" if pnl_pct > 0 else "loss"}


def open_decisions() -> list[dict]:
    with connect() as db:
        return [
            dict(r)
            for r in db.execute("SELECT * FROM decisions WHERE status='open' ORDER BY id DESC")
        ]


def list_decisions(*, status: str | None = None, symbol: str | None = None,
                   limit: int = 50) -> list[dict]:
    sql = "SELECT * FROM decisions"
    where, args = [], []
    if status:
        where.append("status=?")
        args.append(status)
    if symbol:
        where.append("symbol=?")
        args.append(symbol.upper())
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    with connect() as db:
        return [dict(r) for r in db.execute(sql, args)]


def get_decision(decision_id: int) -> dict | None:
    with connect() as db:
        row = db.execute("SELECT * FROM decisions WHERE id=?", (decision_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["reasoning"] = json.loads(d["reasoning"]) if d.get("reasoning") else None
        d["thesis"] = json.loads(d["thesis"]) if d.get("thesis") else None
        out = db.execute(
            "SELECT * FROM outcomes WHERE decision_id=? ORDER BY id DESC", (decision_id,)
        ).fetchone()
        d["outcome"] = dict(out) if out else None
        return d


def list_outcomes(limit: int = 50) -> list[dict]:
    with connect() as db:
        return [
            dict(r)
            for r in db.execute(
                "SELECT o.*, d.symbol, d.direction, d.entry FROM outcomes o "
                "JOIN decisions d ON d.id=o.decision_id "
                "ORDER BY o.id DESC LIMIT ?",
                (int(limit),),
            )
        ]


def equity_curve(limit: int = 500) -> list[dict]:
    """Closed-trade equity curve, oldest first."""
    with connect() as db:
        rows = db.execute(
            "SELECT o.id, o.exit_ts, o.pnl_pct, d.symbol, d.direction FROM outcomes o "
            "JOIN decisions d ON d.id=o.decision_id ORDER BY o.id ASC LIMIT ?",
            (int(limit),),
        ).fetchall()
    eq, out = 100.0, []
    for r in rows:
        eq *= 1 + float(r["pnl_pct"]) / 100
        out.append({
            "id": r["id"], "ts": r["exit_ts"], "symbol": r["symbol"],
            "direction": r["direction"], "pnl_pct": r["pnl_pct"],
            "equity": round(eq, 3),
        })
    return out


def stats() -> dict:
    with connect() as db:
        row = db.execute("SELECT COUNT(*) n, AVG(pnl_pct) avg FROM outcomes").fetchone()
        wins = db.execute("SELECT COUNT(*) FROM outcomes WHERE result='win'").fetchone()[0]
        total = row[0] or 0
        by_dir = db.execute(
            "SELECT d.direction, COUNT(*) n, AVG(o.pnl_pct) avg FROM outcomes o "
            "JOIN decisions d ON d.id=o.decision_id GROUP BY d.direction"
        ).fetchall()
        return {
            "closed_trades": total,
            "win_rate": round(wins / total * 100, 1) if total else None,
            "avg_pnl_pct": round(row[1], 2) if row[1] is not None else None,
            "by_direction": [
                {"direction": d, "n": n, "avg_pnl_pct": round(a, 2) if a is not None else None}
                for d, n, a in by_dir
            ],
        }


def add_lesson(symbol: str, kind: str, lesson: str, source_decision_id: int | None = None) -> int:
    with connect() as db:
        cur = db.execute(
            "INSERT INTO lessons (ts, symbol, kind, lesson, source_decision_id) VALUES (?,?,?,?,?)",
            (
                dt.datetime.now().isoformat(timespec="seconds"),
                symbol,
                kind,
                lesson,
                source_decision_id,
            ),
        )
        return int(cur.lastrowid)


def active_lessons() -> list[dict]:
    with connect() as db:
        return [dict(r) for r in db.execute("SELECT * FROM lessons WHERE active=1 ORDER BY id DESC")]
