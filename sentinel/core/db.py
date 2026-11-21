"""One database seam: SQLite on your machine, Postgres in the cloud.

Set ``DATABASE_URL`` and every query runs against Postgres. Unset, and it runs
against the local SQLite file exactly as before — the same code, the same SQL.

Why a seam and not an ORM: the queries are plain SQL and should stay that way.
The only dialect differences are the autoincrement keyword, the placeholder,
and row shape, so this module translates exactly those three and nothing else.

    from . import db
    with db.connect() as c:
        rows = c.execute("SELECT * FROM decisions WHERE symbol=?", (sym,)).fetchall()
"""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

from .config import DATA_DIR

PG_PREFIXES = ("postgres://", "postgresql://")


def url() -> str:
    return os.environ.get("DATABASE_URL", "").strip()


def is_postgres() -> bool:
    return url().startswith(PG_PREFIXES)


# SQLite accepts a URL as the filename, so a `postgres://` value must never be
# handed to it by mistake.
def sqlite_path() -> Path:
    return DATA_DIR / "sentinel.db"


class Row(dict):
    """A result row: lookup by column name, or by position like sqlite3.Row."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class Cursor:
    """Quacks like a sqlite3 cursor: fetchall/fetchone/lastrowid."""

    def __init__(self, rows: list[Row], lastrowid: int | None = None):
        self._rows = rows
        self.lastrowid = lastrowid

    def fetchall(self) -> list[Row]:
        return self._rows

    def fetchone(self) -> Row | None:
        return self._rows[0] if self._rows else None

    def __iter__(self):
        return iter(self._rows)

    def __len__(self) -> int:
        return len(self._rows)

    def __getitem__(self, i):
        return self._rows[i]


class DB:
    """Context manager matching sqlite3's commit-on-exit behaviour."""

    def __init__(self, path: Path | str | None = None):
        self.row_factory = None          # kept so old call sites keep working
        self._pg = is_postgres()
        if self._pg:
            import psycopg2
            import psycopg2.extras
            self._conn = psycopg2.connect(url())
            self._dict_factory = psycopg2.extras.RealDictCursor
        else:
            target = Path(path) if path else sqlite_path()
            target.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(target))
            self._conn.row_factory = sqlite3.Row

    # -- dialect ------------------------------------------------------------
    def _sql(self, sql: str) -> str:
        if not self._pg:
            return sql
        sql = sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")
        sql = sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT".lower(), "serial primary key")
        return re.sub(r"\?", "%s", sql)

    def _rows(self, cur) -> list[Row]:
        if cur.description is None:
            return []
        return [Row(r) for r in cur.fetchall()]

    # -- API ----------------------------------------------------------------
    def execute(self, sql: str, params: tuple | list = ()) -> Cursor:
        sql = self._sql(sql)
        if self._pg:
            returning = False
            stripped = sql.strip().lower()
            if stripped.startswith("insert") and "returning" not in stripped:
                sql = sql.rstrip().rstrip(";") + " RETURNING id"
                returning = True
            cur = self._conn.cursor(cursor_factory=self._dict_factory)
            try:
                cur.execute(sql, tuple(params))
            except Exception:
                # Not every table has an id column (a cache keyed by name, for
                # one) — fall back to a plain insert rather than losing the write.
                if returning:
                    self._conn.rollback()
                    cur = self._conn.cursor(cursor_factory=self._dict_factory)
                    cur.execute(re.sub(r"\s+RETURNING id\s*$", "", sql, flags=re.I),
                                tuple(params))
                    returning = False
                else:
                    raise
            rows = self._rows(cur)
            self._conn.commit()
            cur.close()
            lastid = rows[0]["id"] if (returning and rows) else None
            return Cursor(rows, lastid)
        cur = self._conn.execute(sql, tuple(params))
        rows = self._rows(cur)
        return Cursor(rows, cur.lastrowid)

    def executemany(self, sql: str, seq) -> None:
        sql = self._sql(sql)
        if self._pg:
            cur = self._conn.cursor()
            cur.executemany(sql, [tuple(p) for p in seq])
            self._conn.commit()
            cur.close()
            return
        self._conn.executemany(sql, [tuple(p) for p in seq])
        self._conn.commit()

    def executescript(self, script: str) -> None:
        for stmt in _statements(script):
            self.execute(stmt)

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "DB":
        return self

    def __exit__(self, *exc) -> bool:
        if exc[0] is None:
            self._conn.commit()
        else:
            self._conn.rollback()
        return False


def _statements(script: str) -> list[str]:
    """Split a schema script on semicolons. These schemas hold no literal ';'."""
    return [s.strip() for s in script.split(";") if s.strip()]


def connect(path: Path | str | None = None) -> DB:
    """Open the database. ``path`` is the SQLite file; ignored on Postgres."""
    return DB(path)
