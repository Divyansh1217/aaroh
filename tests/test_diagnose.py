import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sentinel.core import paper
from sentinel.core.signal import RiskLimits
from sentinel.service import diagnose


def _uptrend(n=400, step=0.5, amp=2.0, period=40.0):
    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=n, freq="D")
    c = [100.0 + i * step + amp * math.sin(i / period) for i in range(n)]
    return pd.DataFrame({"open": c, "high": [x * 1.01 for x in c],
                         "low": [x * 0.99 for x in c], "close": c,
                         "volume": [1e6] * n}, index=idx)


def _chop(n=400):
    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=n, freq="D")
    c = [100.0 + (10 if i % 2 else -10) for i in range(n)]
    return pd.DataFrame({"open": c, "high": [x + 5 for x in c],
                         "low": [x - 5 for x in c], "close": c,
                         "volume": [1e6] * n}, index=idx)


def test_ic_positive_in_a_trend():
    ic = diagnose.information_coefficient(_uptrend(), RiskLimits())
    assert ic["n"] > 50
    assert ic["spearman"] > 0.08
    assert ic["verdict"] == "predicts"


def test_ic_weak_in_a_chop():
    ic = diagnose.information_coefficient(_chop(), RiskLimits())
    assert ic["verdict"] != "predicts"


def test_ic_rejects_short_series():
    ic = diagnose.information_coefficient(_uptrend(60), RiskLimits())
    assert ic["verdict"] == "too short"
    assert ic["spearman"] is None


def test_score_is_a_trailing_return_proxy_in_a_trend():
    t = diagnose.score_vs_trailing(_uptrend(), RiskLimits())
    assert t["corr_composite_vs_20d"] > 0.5
    assert "already risen" in t["reading"]


def test_entry_geometry_reports_distances():
    g = diagnose.entry_geometry(_uptrend(), RiskLimits())
    assert g["stop_distance_pct"] > 0
    assert g["target_distance_pct"] > g["stop_distance_pct"]
    assert g["nominal_reward_risk"] > 1.5


def test_trade_shape_computes_payoff_and_expectancy():
    tr = {"trade_list": [
        {"pnl_rupees": 9000.0, "entry_price": 100.0, "qty": 10.0},
        {"pnl_rupees": 9000.0, "entry_price": 100.0, "qty": 10.0},
        {"pnl_rupees": -7000.0, "entry_price": 100.0, "qty": 10.0},
        {"pnl_rupees": -7000.0, "entry_price": 100.0, "qty": 10.0},
    ], "exit_reasons": {"stop": 2, "target": 2}, "net_pnl": 4000.0}
    s = diagnose.trade_shape(tr)
    assert s["trades"] == 4
    assert s["win_rate"] == 50.0
    assert s["realised_payoff"] == 1.29
    assert s["expectancy_per_trade"] == 1000.0
    assert s["net_pnl"] == 4000.0


def test_trade_shape_empty():
    assert diagnose.trade_shape({"trade_list": []})["trades"] == 0


def test_report_aggregates_symbols():
    rep = diagnose.report(["UP.NS"], lambda s: _uptrend(), RiskLimits(),
                          paper.PaperConfig())
    assert rep["symbols"][0]["symbol"] == "UP.NS"
    assert rep["total_trades"] > 0
    assert rep["mean_ic"] is not None
