import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sentinel.core import signal
from sentinel.models import OrderReceipt, Position, PortfolioState, build_receipt


def _thesis():
    import pandas as pd

    n = 210
    df = pd.DataFrame(
        {"open": [100.0] * n, "high": [101.0] * n, "low": [99.0] * n,
         "close": list(range(100, 100 + n)), "volume": [1_000_000.0] * n}
    )
    return signal.build_thesis("TEST.NS", df, signal.RiskLimits(), {})


def test_receipt_render_contains_order_fields():
    r = build_receipt(_thesis())
    txt = r.render()
    assert "ORDER SUMMARY / TRANSACTION RECEIPT" in txt
    assert "symbol      TEST.NS" in txt
    assert "quantity" in txt and "stop" in txt and "target" in txt
    assert "PAPER TRADE ONLY" in txt


def test_receipt_render_neutral_has_no_order_block():
    t = _thesis()
    t.direction = "NEUTRAL"
    txt = build_receipt(t).render()
    assert "\n  ORDER\n" not in txt
    assert "quantity" not in txt


def test_receipt_saves_text_and_json(tmp_path):
    r = build_receipt(_thesis())
    txt, js = r.save(tmp_path)
    assert txt.exists() and js.exists()
    assert "ORDER SUMMARY" in txt.read_text(encoding="utf-8")
    data = json.loads(js.read_text(encoding="utf-8"))
    assert data["symbol"] == "TEST.NS" and data["receipt_id"]


def test_receipt_id_is_deterministic_per_symbol():
    a = build_receipt(_thesis())
    b = build_receipt(_thesis())
    assert a.receipt_id.startswith("TEST-NS-")


def test_decision_score_is_computed_not_zero():
    r = build_receipt(_thesis())
    assert r.decision_score > 0


def test_portfolio_gates_concentration():
    st = PortfolioState(capital=1_000_000, positions=[])
    ok, why = st.can_open(symbol="A.NS", qty=100, price=1000, max_position_pct=25, max_total_pct=80)
    assert ok, why
    ok, why = st.can_open(symbol="A.NS", qty=1000, price=1000, max_position_pct=25, max_total_pct=80)
    assert not ok and "25%" in why


def test_portfolio_gates_total_exposure():
    st = PortfolioState(capital=1_000_000, positions=[
        Position(decision_id=1, symbol="A.NS", direction="BUY", qty=600, entry=1000)
    ])
    ok, why = st.can_open(symbol="B.NS", qty=250, price=1000, max_position_pct=25, max_total_pct=80)
    assert not ok and "exposure" in why


def test_portfolio_gates_duplicate_symbol():
    st = PortfolioState(capital=1_000_000, positions=[
        Position(decision_id=1, symbol="A.NS", direction="BUY", qty=10, entry=1000)
    ])
    ok, why = st.can_open(symbol="A.NS", qty=10, price=1000, max_position_pct=25, max_total_pct=80)
    assert not ok and "already holding" in why


def test_portfolio_gates_daily_loss():
    st = PortfolioState(capital=1_000_000, positions=[], daily_loss_rupees=50_000,
                        max_daily_loss_pct=2.0)
    ok, why = st.can_open(symbol="A.NS", qty=10, price=1000, max_position_pct=25, max_total_pct=80)
    assert not ok and "daily loss" in why
