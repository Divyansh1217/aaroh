import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sentinel.core import portfolio, signal
from sentinel.core.config import Settings
from sentinel.models import PortfolioState, Position, RiskLimits


def _df(n=260):
    return pd.DataFrame(
        {"open": [100.0] * n, "high": [101.0] * n, "low": [99.0] * n,
         "close": list(range(100, 100 + n)), "volume": [1_000_000.0] * n}
    )


def _settings():
    return Settings.from_dict({
        "risk": {"capital": 1_000_000, "risk_per_trade_pct": 1.0, "max_position_pct": 25.0},
        "market": {"period": "1y", "interval": "1d"},
        "reasoning": {"max_iterations": 1},
    })


def test_state_from_ledger_is_empty_initially(tmp_path, monkeypatch):
    monkeypatch.setattr(portfolio.ledger, "DB_PATH", tmp_path / "x.db")
    st = portfolio.state_from_ledger(1_000_000)
    assert st.positions == [] and st.exposure_pct() == 0.0


def test_gate_order_blocks_oversize():
    st = PortfolioState(capital=1_000_000)
    ok, why = portfolio.gate_order(st, symbol="X.NS", qty=1000, price=500,
                                   max_position_pct=25.0)
    assert not ok


def test_gate_order_allows_normal_size():
    st = PortfolioState(capital=1_000_000)
    ok, why = portfolio.gate_order(st, symbol="X.NS", qty=100, price=500,
                                   max_position_pct=25.0)
    assert ok, why


def test_portfolio_metrics():
    st = PortfolioState(capital=1_000_000, positions=[
        Position(decision_id=1, symbol="A.NS", direction="BUY", qty=100, entry=500),
        Position(decision_id=2, symbol="B.NS", direction="BUY", qty=200, entry=250),
    ])
    assert st.notional() == 100_000.0
    assert st.exposure_pct() == 10.0
    assert st.concentration() == 5.0
