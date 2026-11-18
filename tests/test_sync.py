import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sentinel.core import db, sync


@pytest.fixture(autouse=True)
def _sqlite(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)


def _seed(root: Path) -> None:
    """Write a sentinel.db + paper.db pair into *root*."""
    from sentinel.core import ledger, paper
    for name, schema in (("sentinel.db", ledger._SCHEMA), ("paper.db", paper.SCHEMA)):
        with db.connect(root / name) as c:
            c.executescript(schema)
    with db.connect(root / "sentinel.db") as c:
        c.execute("INSERT INTO decisions (ts,symbol,direction,confidence,composite,"
                  "entry,stop,target,qty,risk_rupees,thesis,indicators,reasoning,"
                  "evidence_score,backend,models) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  ("2026-01-01T00:00:00", "X.NS", "BUY", 1.0, 2.0, 100.0, 95.0,
                   110.0, 10.0, 500.0, "t", "i", "r", 1.0, "rule-based", "[]"))
    with db.connect(root / "paper.db") as c:
        c.execute("INSERT INTO paper_positions (symbol,direction,qty,entry_price,"
                  "entry_ts,stop,target,horizon,status) "
                  "VALUES (?,?,?,?,?,?,?,?,?)",
                  ("X.NS", "BUY", 10.0, 100.0, "2026-01-01T00:00:00", 95.0, 110.0,
                   20, "OPEN"))


def test_export_then_import_preserves_ids(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "DATA_DIR", tmp_path)
    dst = tmp_path / "dst.db"
    _seed(tmp_path)

    out = tmp_path / "export.json"
    sync.export_all(out)
    assert out.exists()

    counts = sync.import_all(out, path=dst)
    assert counts["decisions"] == 1
    assert counts["paper_positions"] == 1

    with db.connect(dst) as c:
        d = c.execute("SELECT * FROM decisions").fetchone()
        assert d["id"] == 1 and d["symbol"] == "X.NS"
        assert d["entry"] == 100.0


def test_import_is_idempotent_enough_to_rerun(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "DATA_DIR", tmp_path)
    dst = tmp_path / "dst.db"
    _seed(tmp_path)
    out = tmp_path / "export.json"
    sync.export_all(out)

    sync.import_all(out, path=dst)
    # a second run skips the duplicate ids rather than crashing
    counts = sync.import_all(out, path=dst)
    assert counts["decisions"] == 0


def test_clear_empties_first(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "DATA_DIR", tmp_path)
    dst = tmp_path / "dst.db"
    _seed(tmp_path)
    out = tmp_path / "export.json"
    sync.export_all(out)

    sync.import_all(out, path=dst)                        # one row
    sync.import_all(out, path=dst, clear=True)            # replace, not append
    with db.connect(dst) as c:
        assert c.execute("SELECT COUNT(*) AS n FROM decisions").fetchone()[0] == 1


def test_export_handles_missing_files(tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "DATA_DIR", tmp_path)
    out = sync.export_all(tmp_path / "e.json")
    payload = __import__("json").loads(out.read_text())
    assert payload["tables"]["decisions"] == []


def test_rejects_unknown_version(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text('{"version": 999, "tables": {}}', encoding="utf-8")
    with pytest.raises(ValueError):
        sync.import_all(bad, path=tmp_path / "x.db")
