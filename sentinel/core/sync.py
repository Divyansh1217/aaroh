"""Move history between the local SQLite files and the cloud Postgres.

Locally the data lives in two files (``sentinel.db`` and ``paper.db``). In the
cloud it is one Postgres database. Export therefore reads both, and import
writes to whichever database the process is configured for.

    python run.py export                 # -> data/export/sentinel-export.json
    python run.py import <file>          # into DATABASE_URL, or local SQLite

Ids are preserved so ``outcomes.decision_id`` keeps pointing at its decision.
On Postgres the serial sequences are reset afterwards, so the next insert does
not collide with a migrated id.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import db
from .config import DATA_DIR

LEDGER_TABLES = ["decisions", "outcomes", "lessons", "runs"]
PAPER_TABLES = ["paper_positions"]
VERSION = 1


def export_all(dest: Path | str | None = None) -> Path:
    dest = Path(dest) if dest else DATA_DIR / "export" / "sentinel-export.json"
    dest.parent.mkdir(parents=True, exist_ok=True)

    payload = {"version": VERSION, "tables": {}}
    for path, tables in ((DATA_DIR / "sentinel.db", LEDGER_TABLES),
                         (DATA_DIR / "paper.db", PAPER_TABLES)):
        if not path.exists():
            payload["tables"].update({t: [] for t in tables})
            continue
        with db.connect(path) as c:
            for t in tables:
                payload["tables"][t] = c.execute(f"SELECT * FROM {t} ORDER BY id").fetchall()

    dest.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return dest


def import_all(source: Path | str, *, clear: bool = False,
               path: Path | str | None = None) -> dict:
    """``path`` overrides the target (used by tests and by ``--db``)."""
    payload = json.loads(Path(source).read_text(encoding="utf-8"))
    if payload.get("version") != VERSION:
        raise ValueError(f"unsupported export version: {payload.get('version')}")

    counts: dict[str, int] = {}
    from . import ledger, paper
    with db.connect(path) as c:
        c.executescript(ledger._SCHEMA)
        c.executescript(paper.SCHEMA)
        for table, rows in payload["tables"].items():
            if clear:
                c.execute(f"DELETE FROM {table}")
            n = 0
            for row in rows:
                cols = list(row.keys())
                placeholders = ",".join("?" * len(cols))
                sql = (f"INSERT INTO {table} ({','.join(cols)}) "
                       f"VALUES ({placeholders})")
                try:
                    c.execute(sql, tuple(row.get(k) for k in cols))
                    n += 1
                except Exception:      # noqa: BLE001 — a duplicate id is not fatal
                    c.commit()
            counts[table] = n
        _resync_sequences(c, list(payload["tables"]))
        c.commit()
    return counts


def _resync_sequences(c, tables: list[str]) -> None:
    """Postgres only: advance each serial sequence past the imported ids."""
    if not db.is_postgres():
        return
    for t in tables:
        c.execute(f"SELECT setval(pg_get_serial_sequence('{t}','id'), "
                  f"COALESCE((SELECT MAX(id) FROM {t}), 1))")


def stats() -> dict:
    out = {}
    for path, tables in ((DATA_DIR / "sentinel.db", LEDGER_TABLES),
                         (DATA_DIR / "paper.db", PAPER_TABLES)):
        if not path.exists():
            out.update({t: 0 for t in tables})
            continue
        with db.connect(path) as c:
            for t in tables:
                out[t] = c.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()[0]
    return out
