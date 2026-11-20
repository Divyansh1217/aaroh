import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sentinel.core import paper
from sentinel.core.signal import RiskLimits


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(paper, "PAPER_DB", tmp_path / "paper.db")


def _uptrend(n=400, start=100.0, step=0.5):
    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=n, freq="D")
    close = [start + i * step for i in range(n)]
    return pd.DataFrame(
        {"open": close, "high": [c * 1.01 for c in close],
         "low": [c * 0.99 for c in close], "close": close,
         "volume": [1_000_000.0] * n}, index=idx)


def _chop(n=400):
    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=n, freq="D")
    close = [100.0 + (10 if i % 2 else -10) for i in range(n)]
    return pd.DataFrame(
        {"open": close, "high": [c + 5 for c in close],
         "low": [c - 5 for c in close], "close": close,
         "volume": [1_000_000.0] * n}, index=idx)


def test_replay_is_pure_and_reports_profit():
    r = paper.replay("UP.NS", _uptrend(), RiskLimits(), paper.PaperConfig())
    assert r["symbol"] == "UP.NS"
    assert r["trades"] > 0
    assert r["return_pct"] > 0
    assert r["profit_factor"] is None or r["profit_factor"] >= 1.0
    assert len(r["equity"]) == r["bars"] + 1 or len(r["equity"]) >= r["bars"]


def test_replay_chop_is_not_profitable():
    r = paper.replay("CH.NS", _chop(), RiskLimits(), paper.PaperConfig())
    assert r["return_pct"] <= 0
    assert r["profit_factor"] is None or r["profit_factor"] < 1.0


def test_replay_records_exit_reasons():
    r = paper.replay("UP.NS", _uptrend(), RiskLimits(), paper.PaperConfig())
    assert set(r["exit_reasons"]) <= {"stop", "target", "horizon"}
    assert sum(r["exit_reasons"].values()) == r["trades"]


def test_stop_checked_before_target(monkeypatch):
    tr = paper.PaperTracker(RiskLimits(), paper.PaperConfig())
    captured = {}
    monkeypatch.setattr(tr, "_settle",
                        lambda row, price, reason, ts: captured.update(
                            price=price, reason=reason))
    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=4, freq="D")
    df = pd.DataFrame(
        {"open": [100.0] * 4, "high": [100.0, 120.0, 100.0, 100.0],
         "low": [100.0, 80.0, 100.0, 100.0], "close": [100.0] * 4,
         "volume": [1e6] * 4}, index=idx)
    row = {"id": 1, "symbol": "X.NS", "qty": 100.0, "entry_price": 100.0,
           "entry_ts": idx[0].isoformat(timespec="seconds"),
           "stop": 90.0, "target": 110.0, "horizon": 20, "bars_held": 0,
           "last_price": 100.0}
    tr._apply_bars(row, df)
    assert captured["reason"] == "stop"
    assert captured["price"] == 90.0


def test_sync_opens_on_buy_and_is_idempotent():
    tr = paper.PaperTracker(RiskLimits(), paper.PaperConfig())
    df = _uptrend()
    first = tr.sync("UP.NS", df)
    assert first["opened"] is not None
    assert len(paper.positions()) == 1
    second = tr.sync("UP.NS", df)
    assert second["opened"] is None
    assert len(paper.positions()) == 1


def test_mark_to_market_refreshes_last_price(tmp_path, monkeypatch):
    import pandas as pd
    from sentinel.core import paper as pm

    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=35, freq="D")
    df = pd.DataFrame({"open": 100.0, "high": 100.0, "low": 100.0,
                       "close": 100.0, "volume": 1e6}, index=idx)
    df.loc[df.index[-1], "close"] = 111.0

    class _MD:
        @staticmethod
        def history(*a, **k):
            return [{"date": d.isoformat(), "open": 100.0, "high": 100.0,
                     "low": 100.0, "close": float(c), "volume": 1e6}
                    for d, c in zip(idx, df["close"])]
        @staticmethod
        def to_frame(rows):
            return pd.DataFrame(rows).set_index("date")

    import sentinel.endpoints.market_data as md
    monkeypatch.setattr(md, "history", _MD.history)
    monkeypatch.setattr(md, "to_frame", _MD.to_frame)
    tr = pm.PaperTracker(RiskLimits(), pm.PaperConfig())
    tr.sync("MM.NS", _uptrend())
    assert pm.positions()[0]["last_price"] != 111.0

    assert pm.mark_to_market() == 1
    assert pm.positions()[0]["last_price"] == 111.0


def test_sync_skips_neutral():
    tr = paper.PaperTracker(RiskLimits(), paper.PaperConfig())
    r = tr.sync("CH.NS", _chop())
    assert r["opened"] is None
    assert r["skipped"]
    assert paper.positions() == []


def test_close_settles_and_summarises():
    tr = paper.PaperTracker(RiskLimits(), paper.PaperConfig())
    tr.sync("UP.NS", _uptrend())
    pid = paper.positions()[0]["id"]
    closed = tr.close(pid, 200.0)
    assert closed["reason"] == "manual"
    assert closed["pnl_rupees"] != 0
    assert paper.positions() == []
    s = paper.summary()
    assert s["closed_trades"] == 1
    assert s["open_positions"] == 0


def test_close_unknown_raises():
    tr = paper.PaperTracker(RiskLimits(), paper.PaperConfig())
    with pytest.raises(LookupError):
        tr.close(99999, 100.0)


def test_summary_handles_empty():
    s = paper.summary()
    assert s["closed_trades"] == 0
    assert s["profit_pct"] == 0.0
    assert s["win_rate"] is None


def test_sync_gate_blocks_non_trending(monkeypatch):
    import sentinel.core.regime as reg

    class _R:
        kind = "range"

    monkeypatch.setattr(reg, "classify", lambda indicators: _R())
    tr = paper.PaperTracker(RiskLimits(), paper.PaperConfig(require_trending=True))
    out = tr.sync("UP.NS", _uptrend())
    assert out["opened"] is None
    assert "regime range" in out["skipped"]


def test_replay_gate_runs_without_crashing():
    r = paper.replay("UP.NS", _uptrend(), RiskLimits(),
                     paper.PaperConfig(require_trending=True))
    assert r["symbol"] == "UP.NS"


def test_from_settings_reads_trending_flag():
    class _S:
        backtest = {"require_trending": True}
        risk = {"capital": 1_000_000}

    assert paper.PaperConfig.from_settings(_S()).require_trending is True
