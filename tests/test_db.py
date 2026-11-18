import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sentinel.core import db


@pytest.fixture(autouse=True)
def _sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)


def test_defaults_to_sqlite():
    assert db.is_postgres() is False


def test_reads_database_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h:5432/d")
    assert db.is_postgres() is True


def test_postgres_url_with_query_string(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@h/d?sslmode=require")
    assert db.is_postgres() is True


def test_blank_url_is_sqlite(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "   ")
    assert db.is_postgres() is False


def test_sql_translation_placeholder():
    c = db.DB.__new__(db.DB)
    c._pg = True
    assert c._sql("SELECT * FROM t WHERE a=? AND b=?") == \
        "SELECT * FROM t WHERE a=%s AND b=%s"


def test_sql_translation_autoincrement():
    c = db.DB.__new__(db.DB)
    c._pg = True
    out = c._sql("id INTEGER PRIMARY KEY AUTOINCREMENT")
    assert "SERIAL PRIMARY KEY" in out and "AUTOINCREMENT" not in out


def test_sql_untouched_on_sqlite():
    c = db.DB.__new__(db.DB)
    c._pg = False
    sql = "id INTEGER PRIMARY KEY AUTOINCREMENT"
    assert c._sql(sql) == sql


def test_row_supports_name_and_position():
    r = db.Row({"a": 1, "b": 2})
    assert r["a"] == 1
    assert r[0] == 1 and r[1] == 2


def test_cursor_quacks():
    cur = db.Cursor([db.Row({"id": 7})], lastrowid=7)
    assert cur.fetchone()["id"] == 7
    assert [r["id"] for r in cur] == [7]
    assert len(cur) == 1 and cur[0]["id"] == 7


def test_round_trip_through_sqlite(tmp_path):
    with db.connect(tmp_path / "t.db") as c:
        c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, v TEXT)")
        assert c.execute("INSERT INTO t (v) VALUES (?)", ("x",)).lastrowid == 1
        assert c.execute("SELECT * FROM t WHERE v=?", ("x",)).fetchone()["v"] == "x"
        assert c.execute("SELECT COUNT(*) AS n FROM t").fetchone()[0] == 1


def test_executemany_and_iter(tmp_path):
    with db.connect(tmp_path / "t.db") as c:
        c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, v TEXT)")
        c.executemany("INSERT INTO t (v) VALUES (?)", [("a",), ("b",)])
        rows = c.execute("SELECT * FROM t ORDER BY id").fetchall()
        assert [r["v"] for r in rows] == ["a", "b"]


def test_context_manager_rolls_back_on_error(tmp_path):
    # Python's sqlite3 opens a transaction for DML, not for DDL, so exercise
    # the rollback with an INSERT.
    p = tmp_path / "t.db"
    with db.connect(p) as c:
        c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, v TEXT)")
    with pytest.raises(RuntimeError):
        with db.connect(p) as c:
            c.execute("INSERT INTO t (v) VALUES (?)", ("rolled back",))
            raise RuntimeError("boom")
    with db.connect(p) as c:
        n = c.execute("SELECT COUNT(*) AS n FROM t").fetchone()[0]
        assert n == 0
