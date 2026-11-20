"""Make the project root importable when running pytest from anywhere."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def _local_database_only(monkeypatch):
    """Keep tests on a local SQLite file.

    The app talks to Postgres whenever ``DATABASE_URL`` is set, and the seam
    deliberately ignores the SQLite path in that case. A shell that has sourced
    the project ``.env`` would otherwise leak real cloud rows into tests that
    expect a fresh file — which looks like test pollution but is an env leak.
    """
    monkeypatch.delenv("DATABASE_URL", raising=False)

